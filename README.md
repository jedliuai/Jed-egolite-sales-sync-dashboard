# Jed-egolite-sales-sync-dashboard

一套轻量、零外部依赖、数据完全留在本地的 **AI 代充 / 分销站经营分析看板**：通过 **ego lite (`ego-browser`)** 复用浏览器登录态一键同步订单、账务流水、余额与提现数据，经 **SQLite** 幂等入库并完成三方账实核对，配合离线 **ECharts 5.6** 交互式仪表盘直观展示每月销售额、进货成本、净利润、毛利率、商品结构与资金流向。

---

## 核心特性

- **ego lite 一键同步（免手填 Cookie / 免抓包）**：调用本机 `ego-browser nodejs` 复用你在 `ego lite` 中已登录的分销后台会话，通过 `page.fetch()` 直接拉取分页 JSON 接口，20~30 秒完成全量增量同步。
- **SQLite 幂等入库 + 三方 ¥0.00 账实核对**：支持主键 `UPSERT`（重复同步不重复记账、提现拆单自动修正），自动校验 `已完成订单总利润 == 账务流水净额 == 已提现 + 提现处理中 + 可提现 + 待结算`。
- **开箱即用的可视化财务驾驶舱**：
  - 月度销售额 / 进货成本 / 净利润 / 毛利率组合图（支持「月度实际额」「日均效率对比」「含本月全月推算」三模式切换 + 点击月份联动下钻）
  - 经营智能洞察卡片（增长提速、定价演进、核心商品利润结构、取消率与资金池提醒）
  - 每日走势、商品利润贡献排行、24 小时 / 星期下单节律、资金闭环环形图
  - 本地 SQLite 数据库四维明细检索（订单 / 流水 / 提现 / 商品定价表）与一键导出 UTF-8 BOM CSV（Excel 直接打开无乱码）
- **100% 本地私密运行**：仅使用 Python 标准库（`http.server` + `sqlite3`）与本地内置离线 ECharts，无外部后端依赖，真实业务数据（`data/`、`config.json`）默认已加入 `.gitignore`。

---

## 工作原理

```text
看板点击「从 ego lite 同步最新数据」
        │
        ▼  POST /api/sync
本地服务 server.py  ──▶  唤起 ego-browser.exe 执行 scripts/sync_from_ego.mjs
                                  │
                                  ▼  复用 ego lite 已登录会话 Cookie
                     page.fetch() 分页拉取订单 / 流水 / 余额 / 提现 / 商品
                                  │
                                  ▼  scripts/build_db.py 清洗、映射与三方核对
                       SQLite 数据库 data/reseller.db
                                  │
                                  ▼  REST API + 本地离线 ECharts 实时渲染
                      http://127.0.0.1:8765 经营看板
```

---

## 快速开始

### 方式一：Demo 演示模式（5 秒体验完整看板）

无需配置真实站点或浏览器，直接生成一份纯虚拟演示数据体验全部图表与筛选：

```bash
python scripts/seed_demo_db.py
python server.py
```

浏览器打开 `http://127.0.0.1:8765` 即可浏览。

### 方式二：连接自己的分销后台（真实同步模式）

1. **创建本地配置文件**（`config.json` 已被 `.gitignore` 忽略，不会上传到 Git）：
   ```bash
   cp config.example.json config.json
   ```
   按需填写 `config.json`：
   ```json
   {
     "backend_origin": "https://your-reseller-backend.example.com",
     "reseller_slug": "your-shop-slug",
     "shop_domain": "your-shop.example.com",
     "dashboard_title": "AI 代充经营分析看板",
     "port": 8765
   }
   ```
2. **在 `ego lite` 中登录你的分销后台**（保持会话有效即可）。
3. **启动看板**：
   - Windows：直接双击 `启动看板.bat`
   - 命令行：`python server.py`
4. 打开 `http://127.0.0.1:8765`，点击右上角 **「从 ego lite 同步最新数据」** 即可自动拉取并入库。

*(注：也附带了备用 Edge 远程调试同步脚本 `scripts/sync_from_edge.py`，支持配合 `edge://inspect/#remote-debugging` 使用。)*

---

## 项目结构

```text
.
├── config.example.json      # 站点配置模板（复制为 config.json 使用）
├── server.py                # 零依赖 Python 本地 Web & SQLite REST API 服务
├── 启动看板.bat              # Windows 一键启动脚本
├── scripts/
│   ├── sync_from_ego.mjs    # ego lite 自动同步脚本（主同步方式）
│   ├── sync_from_edge.py    # Edge CDP 远程调试同步脚本（备用）
│   ├── build_db.py          # JSON 清洗、商品映射与 SQLite 幂等入库
│   └── seed_demo_db.py      # 生成纯虚拟演示数据（保护已有真实库）
└── web/
    ├── index.html           # 财务驾驶舱页面
    ├── styles.css           # 现代浅色金融看板样式
    ├── app.js               # 图表交互、月份下钻与明细检索逻辑
    └── vendor/echarts.min.js # 本地离线 ECharts 5.6
```

---

## 隐私与安全说明

- `data/` 目录（含 `reseller.db` 与 `raw/*.json`）以及 `config.json` 均在 `.gitignore` 中严格排除，**请勿将真实订单、流水、收款账号提交至公开仓库**。
- 看板服务默认仅绑定 `127.0.0.1`，仅限本机访问。

## License

MIT

---

<!-- jedliuai-footer -->
由 **[杰德Jed](https://jedliuai.com/)**（Jed Liu）维护 · 用 AI 重构工作、生活与创作。<br />
[全部开源项目](https://jedliuai.com/open-source/) · [GitHub](https://github.com/jedliuai) · [YouTube](https://www.youtube.com/@jedliuai)
