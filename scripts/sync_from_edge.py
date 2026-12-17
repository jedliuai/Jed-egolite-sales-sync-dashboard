"""
One-click Edge remote-debugging sync script.
Connects to the user's already-open Microsoft Edge browser (via edge://inspect/#remote-debugging),
paginates through 账务流水, 销售订单, 财务概览, 提现管理, 商品管理 inside the currently open tab,
and updates data/reseller.db cleanly via UPSERT.
"""

import asyncio
import json
import os
import sys
import time
import urllib.parse
import websockets

sys.stdout.reconfigure(encoding="utf-8")

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
RAW_DIR = os.path.join(BASE_DIR, "data", "raw")
RAW_SCRAPE_PATH = os.path.join(RAW_DIR, "raw_scrape.json")
RAW_SUP_PATH = os.path.join(RAW_DIR, "raw_supplement.json")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_db  # noqa: E402


def load_backend_host():
    if not os.path.exists(CONFIG_PATH):
        raise RuntimeError("未找到 config.json，请先复制 config.example.json 为 config.json 并配置 backend_origin。")
    with open(CONFIG_PATH, encoding="utf-8") as f:
        cfg = json.load(f)
    origin = (cfg.get("backend_origin") or "").strip()
    host = urllib.parse.urlparse(origin).netloc
    if not host:
        raise RuntimeError("config.json 中缺少有效的 backend_origin。")
    return host


class CDPClient:
    def __init__(self, ws, backend_host):
        self.ws = ws
        self.backend_host = backend_host
        self._next_id = 1
        self._pending = {}
        self.network_responses = []
        self._finished_reqs = set()
        self._reader_task = asyncio.create_task(self._read_loop())

    async def _read_loop(self):
        try:
            async for raw in self.ws:
                data = json.loads(raw)
                if "id" in data:
                    fut = self._pending.pop(data["id"], None)
                    if fut and not fut.done():
                        if "error" in data:
                            fut.set_exception(RuntimeError(f"CDP error: {data['error']}"))
                        else:
                            fut.set_result(data.get("result", {}))
                else:
                    method = data.get("method")
                    params = data.get("params", {})
                    if method == "Network.responseReceived":
                        resp = params.get("response", {})
                        mime = (resp.get("mimeType") or "").lower()
                        rtype = params.get("type", "")
                        url = resp.get("url", "")
                        if ("json" in mime or rtype in ("XHR", "Fetch")) and self.backend_host in url:
                            self.network_responses.append({
                                "requestId": params.get("requestId"),
                                "url": url,
                                "status": resp.get("status"),
                                "mimeType": mime,
                                "body": None,
                            })
                    elif method == "Network.loadingFinished":
                        self._finished_reqs.add(params.get("requestId"))
        except asyncio.CancelledError:
            pass

    async def call(self, method, params=None, session_id=None, timeout=30):
        msg_id = self._next_id
        self._next_id += 1
        fut = asyncio.get_running_loop().create_future()
        self._pending[msg_id] = fut
        payload = {"id": msg_id, "method": method}
        if params is not None:
            payload["params"] = params
        if session_id is not None:
            payload["sessionId"] = session_id
        await self.ws.send(json.dumps(payload))
        return await asyncio.wait_for(fut, timeout=timeout)

    async def eval_js(self, session_id, expr):
        res = await self.call(
            "Runtime.evaluate",
            {"expression": expr, "returnByValue": True, "awaitPromise": True},
            session_id=session_id,
        )
        return res.get("result", {}).get("value")

    async def collect_bodies(self, session_id, start_idx):
        out = []
        for item in self.network_responses[start_idx:]:
            if item["body"] is None:
                for _ in range(15):
                    if item["requestId"] in self._finished_reqs:
                        break
                    await asyncio.sleep(0.1)
                try:
                    body_res = await self.call(
                        "Network.getResponseBody",
                        {"requestId": item["requestId"]},
                        session_id=session_id,
                        timeout=5,
                    )
                    txt = body_res.get("body", "")
                    if txt and (txt.lstrip().startswith("{") or txt.lstrip().startswith("[")):
                        item["body"] = json.loads(txt)
                except Exception:
                    pass
            if isinstance(item.get("body"), (dict, list)):
                out.append({"url": item["url"], "status": item["status"], "body": item["body"]})
        return out

    async def close(self):
        self._reader_task.cancel()


EXTRACT_PAGE_JS = r"""
(() => {
  const main = document.querySelector('main') || document.body;
  const text = (main ? main.innerText : document.body.innerText) || '';
  const pageMatch = text.match(/第\s*(\d+)\s*\/\s*(\d+)\s*页/);
  const currentPage = pageMatch ? parseInt(pageMatch[1], 10) : 1;
  const totalPages = pageMatch ? parseInt(pageMatch[2], 10) : 1;
  const tables = Array.from(document.querySelectorAll('table')).map((tbl, idx) => ({
    idx,
    headers: Array.from(tbl.querySelectorAll('thead th, thead td')).map(el => (el.innerText || el.textContent || '').trim()),
    rows: Array.from(tbl.querySelectorAll('tbody tr')).map(tr =>
      Array.from(tr.querySelectorAll('td, th')).map(td => (td.innerText || td.textContent || '').trim())
    ),
  }));
  const btns = Array.from(document.querySelectorAll('button'));
  const findBtn = (label) => {
    const b = btns.find(el => (el.innerText || el.textContent || '').trim() === label);
    return b ? { found: true, disabled: Boolean(b.disabled || b.getAttribute('aria-disabled') === 'true') } : null;
  };
  return { url: location.href, currentPage, totalPages, hasPageIndicator: Boolean(pageMatch), tables, prevBtn: findBtn('上一页'), nextBtn: findBtn('下一页') };
})()
"""


def click_btn_js(label):
    return f"""
(() => {{
  const b = Array.from(document.querySelectorAll('button')).find(el => (el.innerText || el.textContent || '').trim() === {json.dumps(label)});
  if (!b || b.disabled || b.getAttribute('aria-disabled') === 'true') return false;
  b.scrollIntoView({{ block: 'center', behavior: 'instant' }});
  b.click();
  return true;
}})()
"""


def click_href_js(suffix):
    return f"""
(() => {{
  const a = Array.from(document.querySelectorAll('a')).find(el => (el.getAttribute('href') || '').endsWith({json.dumps(suffix)}));
  if (!a) return false;
  a.click();
  return true;
}})()
"""


def sig(st):
    rows = st["tables"][-1]["rows"] if st.get("tables") else []
    return (st.get("url"), st.get("currentPage"), len(rows), tuple(rows[0]) if rows else (), tuple(rows[-1]) if rows else ())


async def paginate_all(cdp, sid, name, net_start):
    st = await cdp.eval_js(sid, EXTRACT_PAGE_JS)
    while st["currentPage"] > 1:
        old = sig(st)
        target = st["currentPage"] - 1
        if not await cdp.eval_js(sid, click_btn_js("上一页")):
            break
        for _ in range(30):
            await asyncio.sleep(0.35)
            st = await cdp.eval_js(sid, EXTRACT_PAGE_JS)
            if st["currentPage"] == target and sig(st) != old:
                break

    pages = []
    seen = set()
    while True:
        cur_p, tot_p = st["currentPage"], st["totalPages"]
        pages.append({"page": cur_p, "totalPages": tot_p, "url": st["url"], "tables": st["tables"]})
        seen.add(cur_p)
        print(f"  [{name}] page {cur_p}/{tot_p}", flush=True)
        if not st["hasPageIndicator"] or cur_p >= tot_p or not st["nextBtn"] or st["nextBtn"]["disabled"]:
            break
        old = sig(st)
        if not await cdp.eval_js(sid, click_btn_js("下一页")):
            break
        for _ in range(40):
            await asyncio.sleep(0.35)
            st = await cdp.eval_js(sid, EXTRACT_PAGE_JS)
            if st["currentPage"] == cur_p + 1 and sig(st) != old:
                await asyncio.sleep(0.3)
                st = await cdp.eval_js(sid, EXTRACT_PAGE_JS)
                break
        if st["currentPage"] in seen:
            break
    await asyncio.sleep(0.5)
    nets = await cdp.collect_bodies(sid, net_start)
    return {"section": name, "url": st["url"], "pages": pages, "network": nets}


async def sync_now():
    os.makedirs(RAW_DIR, exist_ok=True)
    port_file = os.path.join(os.environ.get("LOCALAPPDATA", ""), r"Microsoft\Edge\User Data\DevToolsActivePort")
    if not os.path.exists(port_file):
        raise RuntimeError("未检测到 Edge 远程调试端口，请在 Edge 打开 edge://inspect/#remote-debugging 并开启允许远程调试。")
    lines = [l.strip() for l in open(port_file, encoding="utf-8").read().splitlines() if l.strip()]
    ws_url = f"ws://127.0.0.1:{lines[0]}{lines[1]}"

    backend_host = load_backend_host()
    async with websockets.connect(ws_url, max_size=None, open_timeout=45) as ws:
        cdp = CDPClient(ws, backend_host)
        try:
            res = await cdp.call("Target.getTargets")
            matches = [t for t in res["targetInfos"] if t.get("type") == "page" and backend_host in t.get("url", "")]
            if not matches:
                raise RuntimeError(f"Edge 中未找到已打开的分销后台页面（{backend_host}）。")
            target = matches[0]
            attach = await cdp.call("Target.attachToTarget", {"targetId": target["targetId"], "flatten": True})
            sid = attach["sessionId"]
            await cdp.call("Network.enable", {}, session_id=sid)

            raw = {"scraped_at": time.strftime("%Y-%m-%d %H:%M:%S"), "sections": {}}
            sup = {}

            # 1. Orders (switch away if needed to ensure page 1 network capture)
            idx = len(cdp.network_responses)
            await cdp.eval_js(sid, click_href_js("/orders"))
            await asyncio.sleep(1.8)
            sup["orders_p1"] = await cdp.collect_bodies(sid, idx)
            raw["sections"]["orders"] = await paginate_all(cdp, sid, "销售订单", idx)

            # 2. Ledger
            idx = len(cdp.network_responses)
            await cdp.eval_js(sid, click_href_js("/ledger"))
            await asyncio.sleep(1.8)
            raw["sections"]["ledger_page1_net"] = await cdp.collect_bodies(sid, idx)
            raw["sections"]["ledger"] = await paginate_all(cdp, sid, "账务流水", idx)

            # 3. Finance
            idx = len(cdp.network_responses)
            await cdp.eval_js(sid, click_href_js("/finance"))
            await asyncio.sleep(1.5)
            sup["finance"] = await cdp.collect_bodies(sid, idx)

            # 4. Withdraws
            idx = len(cdp.network_responses)
            await cdp.eval_js(sid, click_href_js("/withdraws"))
            await asyncio.sleep(1.5)
            sup["withdraws"] = await cdp.collect_bodies(sid, idx)

            # 5. Products
            idx = len(cdp.network_responses)
            await cdp.eval_js(sid, click_href_js("/products"))
            await asyncio.sleep(1.5)
            sup["products"] = await cdp.collect_bodies(sid, idx)

            # Return to ledger
            await cdp.eval_js(sid, click_href_js("/ledger"))

            with open(RAW_SCRAPE_PATH, "w", encoding="utf-8") as f:
                json.dump(raw, f, ensure_ascii=False, indent=2)
            with open(RAW_SUP_PATH, "w", encoding="utf-8") as f:
                json.dump(sup, f, ensure_ascii=False, indent=2)

            build_db.build_from_files(RAW_SCRAPE_PATH, RAW_SUP_PATH)
        finally:
            await cdp.close()


if __name__ == "__main__":
    asyncio.run(sync_now())
