// Reusable ego lite (ego-browser) sync script for reseller backend analytics.
// Reads backend_origin and reseller_slug from local config.json (not committed to git).

const fs = await import("node:fs/promises");
const path = await import("node:path");
const { fileURLToPath } = await import("node:url");

const __filename = fileURLToPath(import.meta.url);
const BASE_DIR = path.dirname(path.dirname(__filename));
const CONFIG_PATH = path.join(BASE_DIR, "config.json");
const RAW_DIR = path.join(BASE_DIR, "data", "raw");

let cfg = {};
try {
  cfg = JSON.parse(await fs.readFile(CONFIG_PATH, "utf-8"));
} catch {
  throw new Error("未找到 config.json，请先复制 config.example.json 为 config.json 并填入你的分销后台地址。");
}

const BACKEND_ORIGIN = String(cfg.backend_origin || "").replace(/\/+$/, "");
const RESELLER_SLUG = String(cfg.reseller_slug || "").replace(/^\/+|\/+$/g, "");
if (!BACKEND_ORIGIN || !RESELLER_SLUG) {
  throw new Error("config.json 缺少 backend_origin 或 reseller_slug 配置。");
}
const BACKEND_HOST = new URL(BACKEND_ORIGIN).host;
const LEDGER_URL = `${BACKEND_ORIGIN}/${RESELLER_SLUG}/ledger`;
const ORDERS_URL = `${BACKEND_ORIGIN}/${RESELLER_SLUG}/orders`;

const NAME = "chatgpt-reseller-sync";
const spaces = await listTaskSpaces();
const existing = spaces.find((s) => s.name === NAME);
const task = !existing
  ? await createTaskSpace(NAME)
  : existing.ownership === "user"
    ? await claimTaskSpace(NAME)
    : existing.ownership === "agentDelegatedToUser"
      ? await takeOverTaskSpace(NAME)
      : await useTaskSpace(NAME);

try {
  const tabs = await task.tabs();
  const targetTab = tabs.find((t) => (t.url || "").includes(BACKEND_HOST)) || tabs[0];
  const page = targetTab?.page || task.page("p1");

  if (!(await page.url()).includes(`${BACKEND_HOST}/${RESELLER_SLUG}`)) {
    await page.goto(LEDGER_URL);
  }

  async function apiGet(apiPath) {
    const res = await page.fetch(apiPath, {
      headers: { Accept: "application/json" },
      timeout: 15_000,
    });
    if (!res.ok) {
      throw new Error(`HTTP ${res.status} on ${apiPath}（请先在 ego lite 中登录分销后台）`);
    }
    const body = typeof res.body === "string" ? JSON.parse(res.body) : res.body;
    if (body?.status_code !== 0) {
      throw new Error(`接口返回异常 ${apiPath}: ${body?.msg || "未登录或会话已过期"}`);
    }
    return { url: res.url, status: res.status, body };
  }

  async function fetchAllPages(label, basePath, pageSize = 20, maxPages = 300) {
    const results = [];
    let pageNum = 1;
    while (pageNum <= maxPages) {
      const res = await apiGet(`${basePath}?page=${pageNum}&page_size=${pageSize}`);
      results.push(res);
      const pag = res.body?.pagination;
      const rows = Array.isArray(res.body?.data) ? res.body.data : [];
      console.log(`  [${label}] page ${pageNum}/${pag?.total_page ?? "?"} (${rows.length} rows)`);
      if (pag && typeof pag.total_page === "number") {
        if (pageNum >= pag.total_page) break;
      } else if (rows.length < pageSize) {
        break;
      }
      pageNum += 1;
    }
    return results;
  }

  const ordersPages = await fetchAllPages("orders", "/api/v1/reseller/orders", 20);
  const ordersStats = await apiGet("/api/v1/reseller/orders/stats");
  const ledgerPages = await fetchAllPages("ledger", "/api/v1/reseller/ledger-entries", 20);
  const dashboard = await apiGet("/api/v1/reseller/dashboard");
  const balances = await apiGet("/api/v1/reseller/balance-accounts");
  const withdrawsPages = await fetchAllPages("withdraws", "/api/v1/reseller/withdraws", 20);
  const productsPages = await fetchAllPages("products", "/api/v1/reseller/product-settings", 20);

  const scrapedAt = new Date().toLocaleString("sv-SE", { timeZone: "Asia/Shanghai" }).replace("T", " ");

  const rawScrape = {
    scraped_at: scrapedAt,
    source: "ego-lite",
    sections: {
      ledger: { section: "账务流水", url: LEDGER_URL, pages: [], network: ledgerPages.slice(1) },
      ledger_page1_net: ledgerPages.slice(0, 1),
      orders: { section: "销售订单", url: ORDERS_URL, pages: [], network: ordersPages.slice(1) },
    },
  };

  const allWithdraws = withdrawsPages.flatMap((p) => (Array.isArray(p.body?.data) ? p.body.data : []));
  const allProducts = productsPages.flatMap((p) => (Array.isArray(p.body?.data) ? p.body.data : []));

  const rawSupplement = {
    source: "ego-lite",
    orders_p1: [ordersPages[0], ordersStats].filter(Boolean),
    finance: [balances, dashboard],
    withdraws: [{ url: `${BACKEND_ORIGIN}/api/v1/reseller/withdraws?page=1&page_size=all`, status: 200, body: { status_code: 0, msg: "success", data: allWithdraws } }],
    products: [{ url: `${BACKEND_ORIGIN}/api/v1/reseller/product-settings?page=1&page_size=all`, status: 200, body: { status_code: 0, msg: "success", data: allProducts } }],
  };

  await fs.mkdir(RAW_DIR, { recursive: true });
  await fs.writeFile(path.join(RAW_DIR, "raw_scrape_ego.json"), JSON.stringify(rawScrape, null, 2), "utf-8");
  await fs.writeFile(path.join(RAW_DIR, "raw_supplement_ego.json"), JSON.stringify(rawSupplement, null, 2), "utf-8");

  console.log("EGO_SYNC_FETCH_OK", scrapedAt);
} finally {
  await task.finish({ keep: [] }).catch(() => {});
}
