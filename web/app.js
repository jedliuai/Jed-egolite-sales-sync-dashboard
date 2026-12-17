const state = {
  overview: null,
  months: [],
  dailyData: null,
  productsData: null,
  withdrawalsData: null,
  selectedMonth: "all",
  monthlyChartMode: "actual",
  productMetric: "profit",
  rhythmMode: "hourly",
  orderPage: 1,
  ledgerPage: 1,
  showFullAccount: false,
  charts: {},
};

const fmtMoney = (v) => {
  const n = Number(v || 0);
  return "¥" + n.toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
};

const fmtShortMoney = (v) => {
  const n = Number(v || 0);
  if (Math.abs(n) >= 10000) return "¥" + (n / 10000).toFixed(2) + "万";
  return "¥" + n.toLocaleString("zh-CN", { minimumFractionDigits: 0, maximumFractionDigits: 0 });
};

const fmtDateTime = (iso) => {
  if (!iso) return "-";
  return iso.replace("T", " ").slice(0, 19);
};

function showToast(msg, ms = 3200) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => el.classList.remove("show"), ms);
}

async function apiGet(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return await res.json();
}

function getChart(id) {
  if (!state.charts[id]) {
    state.charts[id] = echarts.init(document.getElementById(id));
  }
  return state.charts[id];
}

function renderOverview() {
  const ov = state.overview;
  const k = ov.kpi;
  const cf = ov.cashflow;
  const curM = ov.current_month;

  const shopDomain = ov.shop_domain || "my-shop.local";
  const dashTitle = ov.dashboard_title || "AI 代充经营分析看板";
  document.getElementById("shopDomain").textContent = shopDomain;
  const titleEl = document.getElementById("dashboardTitle");
  if (titleEl) titleEl.textContent = dashTitle;
  document.title = `${dashTitle} · ${shopDomain}`;
  document.getElementById("dateSpan").textContent =
    `数据覆盖：${ov.date_range.first_date} 至 ${ov.date_range.last_date}（共 ${ov.date_range.calendar_days} 天 · 更新于 ${ov.scraped_at}）`;

  const diff = Number(cf.reconciliation_diff || 0);
  document.getElementById("reconcileBadge").innerHTML =
    `<span class="reconcile-dot"></span>账实核对误差 ${fmtMoney(Math.abs(diff))}（订单与流水 100% 一致）`;

  // KPI 1: Sales
  document.getElementById("kpiTotalSales").textContent = fmtMoney(k.total_sales);
  document.getElementById("kpiConvRate").textContent = `转化率 ${k.conversion_rate_pct}%`;
  document.getElementById("kpiSalesFoot").innerHTML =
    `<span>有效成交 <strong>${k.completed_orders} 单</strong>（${k.completed_quantity} 件）· 取消 ${k.canceled_orders} 单 · 退款 ${k.refunded_orders} 单</span>` +
    `<span>平均客单价 <strong>${fmtMoney(k.avg_order_value)}</strong></span>`;

  // KPI 2: Profit
  document.getElementById("kpiTotalProfit").textContent = fmtMoney(k.total_profit);
  document.getElementById("kpiAvgProfitBadge").textContent = `单均净利 ${fmtMoney(k.avg_order_profit)}`;
  document.getElementById("kpiProfitFoot").innerHTML =
    `<span>历史日均利润 <strong>${fmtMoney(k.daily_avg_profit)}/天</strong></span>` +
    `<span>单日最高净利 <strong>${ov.best_day ? fmtMoney(ov.best_day.profit_amount) + "（" + ov.best_day.date.slice(5) + "）" : "-"}</strong></span>`;

  // KPI 3: Margin
  const peakM = state.months.reduce((a, b) => (b.margin_pct > (a?.margin_pct || 0) ? b : a), null);
  document.getElementById("kpiMarginPct").textContent = `${k.margin_pct.toFixed(2)}%`;
  document.getElementById("kpiPeakMarginBadge").textContent = peakM ? `峰值 ${peakM.margin_pct}%` : "--";
  document.getElementById("kpiCostFoot").innerHTML =
    `<span>累计进货成本 <strong>${fmtMoney(k.total_cost)}</strong></span>` +
    `<span>每卖出 ¥100 净赚 <strong>${fmtMoney(k.margin_pct)}</strong></span>`;

  // KPI 4: Current Month Pace
  if (curM) {
    const shortM = parseInt(curM.month.slice(5), 10) + "月";
    document.getElementById("kpiPaceLabel").textContent =
      `${shortM}利润${curM.is_partial_month ? `（前${curM.days_elapsed}天）` : ""}`;
    document.getElementById("kpiPaceProfit").textContent = fmtMoney(curM.profit_amount);
    const pacePct = curM.mom_daily_profit_pct;
    document.getElementById("kpiPaceDelta").textContent =
      pacePct != null ? `日均 ${pacePct >= 0 ? "+" : ""}${pacePct}%` : "进行中";
    document.getElementById("kpiPaceFoot").innerHTML =
      `<span>本月已售 <strong>${fmtMoney(curM.sales_amount)}</strong>（${curM.completed_orders}单 · 日均利 ${fmtMoney(curM.daily_profit_avg)}）</span>` +
      (curM.is_partial_month
        ? `<span>按此节奏全月预计：售 <strong>${fmtShortMoney(curM.projected_sales)}</strong> / 利 <strong>${fmtShortMoney(curM.projected_profit)}</strong></span>`
        : `<span>本月毛利率 <strong>${curM.margin_pct}%</strong></span>`);
  }

  // KPI 5: Cashflow
  const locked = Number(cf.locked_amount || 0);
  document.getElementById("kpiAvailable").textContent = fmtMoney(cf.available_balance);
  document.getElementById("kpiPendingBadge").textContent = `待结算 ${fmtMoney(cf.pending_settlement)}`;
  document.getElementById("kpiCashFoot").innerHTML =
    (locked > 0
      ? `<span>提现打款中 <strong style="color:#6d28d9">${fmtMoney(locked)}</strong>（${cf.pending_withdraw_count || 1} 笔）· 待确认 ${cf.pending_order_count} 单</span>`
      : `<span>待确认 <strong>${cf.pending_order_count} 笔</strong>（3天结算期自动转入）</span>`) +
    `<span>累计已打款 <strong>${fmtMoney(cf.total_withdrawn)}</strong>（${cf.withdraw_count} 笔）</span>`;

  // Pricing evolution strip
  const evo = ov.plus_pricing_evolution || [];
  document.getElementById("pricingSteps").innerHTML = evo
    .map(
      (e) => `
      <div class="pricing-step">
        <div class="m">${e.month}（${e.cnt}单）</div>
        <div class="p num">均价 ${fmtMoney(e.avg_price)}</div>
        <div class="pr num">单利 ${fmtMoney(e.avg_profit)} · ${e.margin_pct}%</div>
      </div>`
    )
    .join("");

  // Insights
  document.getElementById("insightsGrid").innerHTML = (ov.insights || [])
    .map(
      (ins) => `
      <article class="insight-card ${ins.tone || ""}">
        <span class="insight-tag">${ins.tag}</span>
        <div class="insight-title">${ins.title}</div>
        <p class="insight-detail">${ins.detail}</p>
      </article>`
    )
    .join("");

  // Cashflow Donut & Grid
  renderCashChart(cf);
}

function renderCashChart(cf) {
  const chart = getChart("cashChart");
  const locked = Number(cf.locked_amount || 0);
  const slices = [
    { value: cf.total_withdrawn, name: "已提现打款", itemStyle: { color: "#059669" } },
    { value: cf.available_balance, name: "当前可提现", itemStyle: { color: "#2563eb" } },
    { value: cf.pending_settlement, name: "待确认结算", itemStyle: { color: "#f59e0b" } },
  ];
  if (locked > 0) {
    slices.push({ value: locked, name: "提现处理中", itemStyle: { color: "#7c3aed" } });
  }

  chart.setOption({
    tooltip: {
      trigger: "item",
      formatter: (p) => `${p.name}<br/><b>${fmtMoney(p.value)}</b>（占比 ${p.percent}%）`,
    },
    legend: {
      bottom: 0,
      textStyle: { color: "#475569", fontSize: 12 },
    },
    series: [
      {
        type: "pie",
        radius: ["48%", "70%"],
        center: ["50%", "43%"],
        minAngle: 6,
        avoidLabelOverlap: true,
        itemStyle: { borderRadius: 6, borderColor: "#fff", borderWidth: 3 },
        label: {
          show: true,
          formatter: "{b} {d}%",
          fontSize: 11.5,
          color: "#334155",
        },
        labelLine: { length: 10, length2: 14 },
        data: slices,
      },
    ],
  });

  document.getElementById("cashAuditPill").textContent = `账实核对 ¥${Math.abs(cf.reconciliation_diff).toFixed(2)} 误差`;
  document.getElementById("cashGrid").innerHTML = `
    <div class="cash-item">
      <div class="lbl">已提现打款（${cf.withdraw_count}笔）</div>
      <div class="val num" style="color:#059669">${fmtMoney(cf.total_withdrawn)}</div>
    </div>
    ${
      locked > 0
        ? `<div class="cash-item">
            <div class="lbl">提现处理中（${cf.pending_withdraw_count || 1}笔）</div>
            <div class="val num" style="color:#7c3aed">${fmtMoney(locked)}</div>
          </div>`
        : ""
    }
    <div class="cash-item">
      <div class="lbl">当前可提现</div>
      <div class="val num" style="color:#2563eb">${fmtMoney(cf.available_balance)}</div>
    </div>
    <div class="cash-item">
      <div class="lbl">待结算（${cf.pending_order_count}单）</div>
      <div class="val num" style="color:#d97706">${fmtMoney(cf.pending_settlement)}</div>
    </div>
  `;
}

function renderMonthlyChart() {
  const chart = getChart("monthlyChart");
  const mode = state.monthlyChartMode;
  const ms = state.months;

  const labels = ms.map((m) => (m.is_partial_month ? `${m.month}\n(前${m.days_elapsed}天)` : m.month));

  let salesData, costData, profitData, yName;
  if (mode === "daily") {
    salesData = ms.map((m) => m.daily_sales_avg);
    costData = ms.map((m) => Number((m.cost_amount / m.days_elapsed).toFixed(2)));
    profitData = ms.map((m) => m.daily_profit_avg);
    yName = "日均金额 (CNY/天)";
  } else if (mode === "projected") {
    salesData = ms.map((m) => m.projected_sales);
    costData = ms.map((m) => Number((m.projected_sales - m.projected_profit).toFixed(2)));
    profitData = ms.map((m) => m.projected_profit);
    yName = "月度金额 (CNY · 含推算)";
  } else {
    salesData = ms.map((m) => m.sales_amount);
    costData = ms.map((m) => m.cost_amount);
    profitData = ms.map((m) => m.profit_amount);
    yName = "月度金额 (CNY)";
  }
  const marginData = ms.map((m) => m.margin_pct);

  chart.setOption({
    tooltip: {
      trigger: "axis",
      axisPointer: { type: "shadow" },
      backgroundColor: "rgba(15,23,42,0.94)",
      borderWidth: 0,
      textStyle: { color: "#f8fafc", fontSize: 12.5 },
      formatter: (params) => {
        const idx = params[0].dataIndex;
        const m = ms[idx];
        const tag = m.is_partial_month ? `（进行中·前${m.days_elapsed}天）` : "";
        let html = `<div style="font-weight:700;margin-bottom:6px">${m.month} ${tag}</div>`;
        html += `<div>成交订单：<b>${m.completed_orders}</b> 单（取消 ${m.canceled_orders}，退款 ${m.refunded_orders}）</div>`;
        html += `<div style="margin-top:4px;color:#93c5fd">销售额：<b>${fmtMoney(m.sales_amount)}</b>（日均 ${fmtMoney(m.daily_sales_avg)}）</div>`;
        html += `<div style="color:#cbd5e1">进货成本：<b>${fmtMoney(m.cost_amount)}</b></div>`;
        html += `<div style="color:#6ee7b7">净利润：<b>${fmtMoney(m.profit_amount)}</b>（日均 ${fmtMoney(m.daily_profit_avg)}）</div>`;
        html += `<div style="color:#fcd34d">毛利率：<b>${m.margin_pct.toFixed(2)}%</b></div>`;
        if (m.is_partial_month) {
          html += `<div style="margin-top:6px;padding-top:5px;border-top:1px solid rgba(255,255,255,0.15);color:#bfdbfe">按当前日均推算全月：售 ${fmtShortMoney(m.projected_sales)} / 利 ${fmtShortMoney(m.projected_profit)}</div>`;
        }
        return html;
      },
    },
    legend: {
      top: 0,
      textStyle: { color: "#475569", fontSize: 12 },
    },
    grid: { left: 62, right: 54, top: 44, bottom: 40 },
    xAxis: {
      type: "category",
      data: labels,
      axisLine: { lineStyle: { color: "#cbd5e1" } },
      axisLabel: { color: "#334155", fontWeight: 600, fontSize: 12 },
    },
    yAxis: [
      {
        type: "value",
        name: yName,
        nameTextStyle: { color: "#64748b", fontSize: 11 },
        splitLine: { lineStyle: { color: "#eef2f7", type: "dashed" } },
        axisLabel: { color: "#64748b", formatter: (v) => "¥" + v },
      },
      {
        type: "value",
        name: "毛利率 %",
        min: 0,
        max: 30,
        nameTextStyle: { color: "#d97706", fontSize: 11 },
        splitLine: { show: false },
        axisLabel: { color: "#d97706", formatter: "{value}%" },
      },
    ],
    series: [
      {
        name: "销售额",
        type: "bar",
        barMaxWidth: 30,
        itemStyle: { color: "#2563eb", borderRadius: [6, 6, 0, 0] },
        label: {
          show: true,
          position: "top",
          fontSize: 11,
          color: "#1e40af",
          fontWeight: 600,
          formatter: (p) => fmtShortMoney(p.value),
        },
        data: salesData,
      },
      {
        name: "进货成本",
        type: "bar",
        barMaxWidth: 26,
        itemStyle: { color: "#cbd5e1", borderRadius: [6, 6, 0, 0] },
        data: costData,
      },
      {
        name: "净利润",
        type: "bar",
        barMaxWidth: 30,
        itemStyle: { color: "#059669", borderRadius: [6, 6, 0, 0] },
        label: {
          show: true,
          position: "top",
          fontSize: 11,
          color: "#047857",
          fontWeight: 700,
          formatter: (p) => "¥" + Math.round(p.value),
        },
        data: profitData,
      },
      {
        name: "毛利率",
        type: "line",
        yAxisIndex: 1,
        smooth: 0.25,
        symbolSize: 8,
        lineStyle: { width: 2.5, color: "#f59e0b" },
        itemStyle: { color: "#f59e0b", borderColor: "#fff", borderWidth: 2 },
        label: {
          show: true,
          position: "top",
          distance: 6,
          fontSize: 11,
          fontWeight: 700,
          color: "#b45309",
          formatter: (p) => `${p.value}%`,
        },
        data: marginData,
      },
    ],
  });

  chart.off("click");
  chart.on("click", (params) => {
    const clickedMonth = ms[params.dataIndex]?.month;
    if (clickedMonth) {
      selectMonth(state.selectedMonth === clickedMonth ? "all" : clickedMonth);
    }
  });
}

function renderMonthlyTable() {
  const tbody = document.getElementById("monthlyTableBody");
  const ms = state.months;
  let totOrders = 0,
    totSales = 0,
    totProfit = 0;

  const rowsHtml = ms
    .map((m) => {
      totOrders += m.completed_orders;
      totSales += m.sales_amount;
      totProfit += m.profit_amount;
      const sel = state.selectedMonth === m.month ? "selected" : "";
      const partialTag = m.is_partial_month
        ? `<span class="pill pill-blue" style="margin-left:5px;font-size:10.5px">前${m.days_elapsed}天</span>`
        : "";
      const delta =
        m.mom_daily_profit_pct == null
          ? `<div style="font-size:11px;color:var(--text-muted)">试水首月</div>`
          : m.mom_daily_profit_pct > 500
          ? `<div class="delta-up">正式起量</div>`
          : `<div class="${m.mom_daily_profit_pct >= 0 ? "delta-up" : "delta-down"}">${m.mom_daily_profit_pct >= 0 ? "+" : ""}${m.mom_daily_profit_pct}%</div>`;
      return `
        <tr class="month-row ${sel}" data-month="${m.month}">
          <td><strong>${m.month}</strong>${partialTag}</td>
          <td class="align-right num">${m.completed_orders}</td>
          <td class="align-right num" style="font-weight:600;color:#1e40af">${fmtMoney(m.sales_amount)}</td>
          <td class="align-right num" style="font-weight:700;color:#059669">${fmtMoney(m.profit_amount)}</td>
          <td class="align-right num"><span class="pill ${m.margin_pct >= 20 ? "pill-green" : "pill-gray"}">${m.margin_pct.toFixed(2)}%</span></td>
          <td class="align-right num"><div>${fmtMoney(m.daily_profit_avg)}/天</div>${delta}</td>
        </tr>`;
    })
    .join("");

  const totMargin = totSales > 0 ? ((totProfit * 100) / totSales).toFixed(2) : "0.00";
  const ov = state.overview;
  tbody.innerHTML =
    rowsHtml +
    `<tr class="total-row">
      <td>合计</td>
      <td class="align-right num">${totOrders}</td>
      <td class="align-right num" style="color:#1e40af">${fmtMoney(totSales)}</td>
      <td class="align-right num" style="color:#059669">${fmtMoney(totProfit)}</td>
      <td class="align-right num">${totMargin}%</td>
      <td class="align-right num">${fmtMoney(ov?.kpi?.daily_avg_profit || 0)}/天</td>
    </tr>`;

  tbody.querySelectorAll("tr.month-row").forEach((tr) => {
    tr.addEventListener("click", () => {
      const m = tr.dataset.month;
      selectMonth(state.selectedMonth === m ? "all" : m);
    });
  });
}

function renderDailyChart() {
  const chart = getChart("dailyChart");
  const list = state.dailyData?.daily || [];
  const dates = list.map((d) => d.date.slice(5));
  const sales = list.map((d) => d.sales_amount);
  const profits = list.map((d) => d.profit_amount);

  document.getElementById("dailySubtitle").textContent =
    state.selectedMonth === "all"
      ? `全部历史共 ${list.length} 天连续日度走势（点击右上角或月表可切换单月）`
      : `当前筛选：${state.selectedMonth} 每日销售额与利润波动`;

  chart.setOption({
    tooltip: {
      trigger: "axis",
      backgroundColor: "rgba(15,23,42,0.94)",
      borderWidth: 0,
      textStyle: { color: "#f8fafc", fontSize: 12.5 },
      formatter: (params) => {
        const d = list[params[0].dataIndex];
        return `
          <div style="font-weight:700;margin-bottom:5px">${d.date}</div>
          <div>成交订单：<b>${d.completed_orders}</b> 单（取消 ${d.canceled_orders} 单）</div>
          <div style="color:#93c5fd">销售额：<b>${fmtMoney(d.sales_amount)}</b></div>
          <div style="color:#6ee7b7">净利润：<b>${fmtMoney(d.profit_amount)}</b></div>
          <div style="color:#fcd34d">当日毛利率：<b>${d.margin_pct}%</b></div>`;
      },
    },
    legend: { top: 0, textStyle: { color: "#475569", fontSize: 12 } },
    grid: { left: 56, right: 20, top: 40, bottom: 36 },
    xAxis: {
      type: "category",
      data: dates,
      axisLine: { lineStyle: { color: "#cbd5e1" } },
      axisLabel: { color: "#64748b", fontSize: 11 },
    },
    yAxis: {
      type: "value",
      splitLine: { lineStyle: { color: "#eef2f7", type: "dashed" } },
      axisLabel: { color: "#64748b", formatter: (v) => "¥" + v },
    },
    series: [
      {
        name: "日销售额",
        type: "bar",
        barMaxWidth: 16,
        itemStyle: { color: "rgba(37, 99, 235, 0.24)", borderRadius: [4, 4, 0, 0] },
        data: sales,
      },
      {
        name: "日净利润",
        type: "line",
        smooth: 0.3,
        symbolSize: 5,
        lineStyle: { width: 2.5, color: "#059669" },
        itemStyle: { color: "#059669" },
        areaStyle: {
          color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
            { offset: 0, color: "rgba(16, 185, 129, 0.28)" },
            { offset: 1, color: "rgba(16, 185, 129, 0.02)" },
          ]),
        },
        data: profits,
      },
    ],
  });
}

function renderProductChart() {
  const chart = getChart("productChart");
  const raw = [...(state.productsData?.by_product || [])];
  const metric = state.productMetric;

  raw.sort((a, b) => b[metric] - a[metric]);
  const top = raw.slice(0, 9).reverse();

  const shortProdName = (name) => {
    const map = {
      "ChatGPT Plus 月卡（菲区官方）": "ChatGPT Plus（菲区）",
      "ChatGPT Plus 月卡（iOS礼品卡）": "ChatGPT Plus（iOS）",
      "ChatGPT 5X Pro 月卡": "ChatGPT 5X Pro",
      "ChatGPT Pro 10x 月卡": "ChatGPT Pro 10x",
      "Codex 接码验证（美国号码）": "Codex 接码验证",
      "Claude 中转站 100美金 API": "Claude 100美金 API",
      "Claude Pro 成品号": "Claude Pro 成品号",
      "组合单：ChatGPT Plus(iOS) + Codex接码": "组合单 (Plus+Codex)",
      "美区/港区 Apple ID": "美区/港区 Apple ID",
      "Muse AI 成品账号": "Muse AI 成品号",
    };
    return map[name] || (name.length > 15 ? name.slice(0, 14) + "…" : name);
  };
  const names = top.map((p) => shortProdName(p.product));
  const values = top.map((p) => p[metric]);
  const color = metric === "profit" ? "#059669" : metric === "sales" ? "#2563eb" : "#6366f1";

  document.getElementById("productSubtitle").textContent =
    state.selectedMonth === "all"
      ? "全部已成交订单商品线贡献排行（鼠标悬停看毛利率与占比）"
      : `${state.selectedMonth} 商品线贡献排行`;

  chart.setOption({
    tooltip: {
      trigger: "axis",
      axisPointer: { type: "shadow" },
      backgroundColor: "rgba(15,23,42,0.94)",
      borderWidth: 0,
      textStyle: { color: "#f8fafc", fontSize: 12.5 },
      formatter: (params) => {
        const p = top[params[0].dataIndex];
        return `
          <div style="font-weight:700;margin-bottom:5px">${p.product}</div>
          <div>成交单数：<b>${p.orders}</b> 单</div>
          <div style="color:#93c5fd">销售额：<b>${fmtMoney(p.sales)}</b>（占 ${p.sales_share_pct}%）</div>
          <div style="color:#6ee7b7">净利润：<b>${fmtMoney(p.profit)}</b>（占 ${p.profit_share_pct}%）</div>
          <div style="color:#fcd34d">毛利率：<b>${p.margin_pct}%</b> · 单均净利 <b>${fmtMoney(p.avg_profit)}</b></div>`;
      },
    },
    grid: { left: 150, right: 112, top: 14, bottom: 26 },
    xAxis: {
      type: "value",
      splitLine: { lineStyle: { color: "#eef2f7", type: "dashed" } },
      axisLabel: {
        color: "#64748b",
        fontSize: 11,
        formatter: (v) => (metric === "orders" ? v + "单" : "¥" + v),
      },
    },
    yAxis: {
      type: "category",
      data: names,
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { color: "#334155", fontSize: 12 },
    },
    series: [
      {
        type: "bar",
        barMaxWidth: 20,
        itemStyle: { color, borderRadius: [0, 6, 6, 0] },
        label: {
          show: true,
          position: "right",
          fontSize: 11.5,
          fontWeight: 600,
          color: "#334155",
          formatter: (p) => {
            const item = top[p.dataIndex];
            if (metric === "orders") return `${p.value} 单`;
            const share = metric === "profit" ? item.profit_share_pct : item.sales_share_pct;
            return `${fmtShortMoney(p.value)} (${share}%)`;
          },
        },
        data: values,
      },
    ],
  });
}

function renderRhythmChart() {
  const chart = getChart("rhythmChart");
  if (state.rhythmMode === "hourly") {
    const list = state.dailyData?.hourly || [];
    chart.setOption({
      tooltip: {
        trigger: "axis",
        formatter: (params) => {
          const item = list[params[0].dataIndex];
          return `${String(item.hour).padStart(2, "0")}:00 - ${String(item.hour).padStart(2, "0")}:59<br/>成交 <b>${item.orders}</b> 单<br/>销售额 <b>${fmtMoney(item.sales)}</b><br/>净利润 <b>${fmtMoney(item.profit)}</b>`;
        },
      },
      grid: { left: 42, right: 16, top: 20, bottom: 30 },
      xAxis: {
        type: "category",
        data: list.map((h) => `${h.hour}点`),
        axisLabel: { color: "#64748b", fontSize: 11, interval: 1 },
        axisLine: { lineStyle: { color: "#cbd5e1" } },
      },
      yAxis: {
        type: "value",
        splitLine: { lineStyle: { color: "#eef2f7", type: "dashed" } },
        axisLabel: { color: "#64748b" },
      },
      series: [
        {
          name: "成交单数",
          type: "bar",
          barMaxWidth: 18,
          itemStyle: {
            borderRadius: [5, 5, 0, 0],
            color: (p) => (p.value >= 10 ? "#059669" : "#60a5fa"),
          },
          data: list.map((h) => h.orders),
        },
      ],
    });
  } else {
    const list = state.dailyData?.weekday || [];
    chart.setOption({
      tooltip: {
        trigger: "axis",
        formatter: (params) => {
          const item = list[params[0].dataIndex];
          return `${item.label}<br/>成交 <b>${item.orders}</b> 单<br/>销售额 <b>${fmtMoney(item.sales)}</b><br/>净利润 <b>${fmtMoney(item.profit)}</b>`;
        },
      },
      grid: { left: 52, right: 16, top: 24, bottom: 30 },
      xAxis: {
        type: "category",
        data: list.map((w) => w.label),
        axisLabel: { color: "#334155", fontWeight: 600 },
        axisLine: { lineStyle: { color: "#cbd5e1" } },
      },
      yAxis: {
        type: "value",
        splitLine: { lineStyle: { color: "#eef2f7", type: "dashed" } },
        axisLabel: { color: "#64748b", formatter: (v) => "¥" + v },
      },
      series: [
        {
          name: "净利润",
          type: "bar",
          barMaxWidth: 32,
          itemStyle: { color: "#059669", borderRadius: [6, 6, 0, 0] },
          label: { show: true, position: "top", fontSize: 11.5, color: "#047857", formatter: (p) => "¥" + Math.round(p.value) },
          data: list.map((w) => w.profit),
        },
      ],
    });
  }
}

function statusPill(status) {
  const map = {
    completed: ["已完成", "pill-green"],
    pending_payment: ["待支付", "pill-amber"],
    canceled: ["已取消", "pill-gray"],
    refunded: ["已退款", "pill-red"],
    credited: ["已入账", "pill-green"],
    pending: ["待确认", "pill-amber"],
    wd_pending: ["打款处理中", "pill-purple"],
    unavailable: ["未入账", "pill-gray"],
    pending_confirm: ["待确认", "pill-amber"],
    available: ["可提现", "pill-blue"],
    locked: ["提现处理中", "pill-purple"],
    withdrawn: ["已提现", "pill-green"],
    paid: ["已打款", "pill-green"],
    order_profit: ["订单收益", "pill-green"],
    refund_deduct: ["退款扣回", "pill-red"],
  };
  const [label, cls] = map[status] || [status, "pill-gray"];
  return `<span class="pill ${cls}">${label}</span>`;
}

async function loadOrdersTable() {
  const qs = new URLSearchParams({
    month: document.getElementById("ordMonth").value,
    status: document.getElementById("ordStatus").value,
    category: document.getElementById("ordCategory").value,
    sort: document.getElementById("ordSort").value,
    q: document.getElementById("ordSearch").value.trim(),
    page: String(state.orderPage),
    page_size: "15",
  });
  const data = await apiGet(`/api/orders?${qs}`);
  document.getElementById("tabCntOrders").textContent = state.overview?.kpi?.total_orders || data.total;
  const s = data.summary;
  document.getElementById("ordSummary").innerHTML =
    `筛选结果 <b>${s.total}</b> 单（有效 ${s.completed_count || 0}）｜ 销售额 <b>${fmtMoney(s.sales)}</b> ｜ 成本 ${fmtMoney(s.cost)} ｜ 利润 <b style="color:#059669">${fmtMoney(s.profit)}</b>`;

  // Populate category select once
  const catSel = document.getElementById("ordCategory");
  if (catSel.options.length <= 1 && data.categories) {
    data.categories.forEach((c) => {
      const opt = document.createElement("option");
      opt.value = c;
      opt.textContent = c;
      catSel.appendChild(opt);
    });
  }

  document.getElementById("ordersTableBody").innerHTML = data.items
    .map(
      (o) => `
      <tr>
        <td class="mono">${o.order_no}</td>
        <td class="product-cell" title="${o.inferred_product}">${o.inferred_product}</td>
        <td>${statusPill(o.status)}</td>
        <td class="align-right num" style="font-weight:600">${fmtMoney(o.total_amount)}</td>
        <td class="align-right num" style="color:var(--text-muted)">${fmtMoney(o.base_amount)}</td>
        <td class="align-right num" style="font-weight:700;color:${o.status === "completed" ? "#059669" : "#94a3b8"}">${fmtMoney(o.profit_amount)}</td>
        <td class="align-right num">${o.margin_rate.toFixed(1)}%</td>
        <td>${statusPill(o.profit_status)}</td>
        <td class="mono" style="color:var(--text-secondary)">${fmtDateTime(o.created_at)}</td>
      </tr>`
    )
    .join("");

  const maxPage = Math.max(1, Math.ceil(data.total / data.page_size));
  document.getElementById("ordPageInfo").textContent = `第 ${data.page} / ${maxPage} 页（共 ${data.total} 条）`;
  document.getElementById("ordPrev").disabled = data.page <= 1;
  document.getElementById("ordNext").disabled = data.page >= maxPage;
}

async function loadLedgerTable() {
  const qs = new URLSearchParams({
    month: document.getElementById("ledMonth").value,
    status: document.getElementById("ledStatus").value,
    type: document.getElementById("ledType").value,
    page: String(state.ledgerPage),
    page_size: "20",
  });
  const data = await apiGet(`/api/ledger?${qs}`);
  document.getElementById("tabCntLedger").textContent = state.overview?.cashflow?.ledger_entries_count || data.total;
  document.getElementById("ledSummary").innerHTML =
    `共 <b>${data.summary.total}</b> 条流水 ｜ 净额合计 <b style="color:#059669">${fmtMoney(data.summary.total_amount)}</b>`;

  document.getElementById("ledgerTableBody").innerHTML = data.items
    .map(
      (l) => `
      <tr>
        <td class="mono">#${l.id}</td>
        <td class="mono">${l.order_id || "-"}</td>
        <td>${statusPill(l.type)}</td>
        <td class="align-right num" style="font-weight:700;color:${l.amount >= 0 ? "#059669" : "#dc2626"}">
          ${l.amount >= 0 ? "+" : ""}${fmtMoney(l.amount)}
        </td>
        <td>${statusPill(l.status)}</td>
        <td class="mono">${l.withdraw_request_id ? "#" + l.withdraw_request_id : "-"}</td>
        <td class="mono" style="color:var(--text-secondary)">${fmtDateTime(l.available_at)}</td>
        <td class="mono" style="color:var(--text-secondary)">${fmtDateTime(l.created_at)}</td>
      </tr>`
    )
    .join("");

  const maxPage = Math.max(1, Math.ceil(data.total / data.page_size));
  document.getElementById("ledPageInfo").textContent = `第 ${data.page} / ${maxPage} 页（共 ${data.total} 条）`;
  document.getElementById("ledPrev").disabled = data.page <= 1;
  document.getElementById("ledNext").disabled = data.page >= maxPage;
}

function renderWithdrawalsTable() {
  const wd = state.withdrawalsData;
  if (!wd) return;
  document.getElementById("tabCntWithdrawals").textContent = wd.count;
  document.getElementById("wdSummary").innerHTML =
    `已打款 <b>${wd.paid_count ?? wd.count}</b> 笔（<b style="color:#059669">${fmtMoney(wd.total_amount)}</b>）` +
    (wd.pending_amount > 0 ? ` ｜ 打款处理中 <b>${wd.pending_count}</b> 笔（<b style="color:#7c3aed">${fmtMoney(wd.pending_amount)}</b>）` : "") +
    ` ｜ 平均到账耗时 <b>${(wd.avg_processing_hours / 24).toFixed(1)} 天</b>`;

  document.getElementById("withdrawalsTableBody").innerHTML = wd.items
    .map(
      (w) => `
      <tr>
        <td class="mono">#${w.id}</td>
        <td class="align-right num" style="font-weight:700;color:#059669">${fmtMoney(w.amount)}</td>
        <td>${w.channel === "alipay" ? "支付宝" : w.channel}</td>
        <td>${w.payee_name || "-"}</td>
        <td class="mono">${state.showFullAccount ? w.account : w.account_masked}</td>
        <td>${statusPill(w.status === "pending" ? "wd_pending" : w.status)}</td>
        <td class="mono">${fmtDateTime(w.created_at)}</td>
        <td class="mono">${fmtDateTime(w.processed_at)}</td>
        <td class="align-right num">${w.processing_hours != null ? (w.processing_hours / 24).toFixed(1) + " 天" : "-"}</td>
      </tr>`
    )
    .join("");
}

function renderCatalogTable() {
  const list = state.productsData?.catalog || [];
  document.getElementById("tabCntCatalog").textContent = list.length;
  document.getElementById("catalogTableBody").innerHTML = list
    .map(
      (p) => `
      <tr>
        <td class="product-cell" style="max-width:420px" title="${p.title}">${p.title}</td>
        <td class="align-right num">${p.settlement_price != null ? fmtMoney(p.settlement_price) : "-"}</td>
        <td class="align-right num" style="font-weight:600">${p.selling_price != null ? fmtMoney(p.selling_price) : "-"}</td>
        <td class="align-right num" style="font-weight:700;color:#059669">${p.unit_profit != null ? fmtMoney(p.unit_profit) : "-"}</td>
        <td class="align-right num">${p.margin_rate != null ? p.margin_rate.toFixed(1) + "%" : "-"}</td>
        <td class="align-right num">${p.completed_orders}</td>
        <td class="align-right num" style="font-weight:700">${p.completed_quantity}</td>
        <td>${p.is_active ? '<span class="pill pill-green">在售</span>' : '<span class="pill pill-gray">历史商品</span>'}</td>
      </tr>`
    )
    .join("");
}

function populateMonthSelectors() {
  const opts = `<option value="all">全部月份</option>` + state.months.map((m) => `<option value="${m.month}">${m.month}</option>`).join("");
  document.getElementById("ordMonth").innerHTML = opts;
  document.getElementById("ledMonth").innerHTML = opts;

  const sw = document.getElementById("dailyMonthSwitch");
  sw.innerHTML =
    `<button class="seg-btn ${state.selectedMonth === "all" ? "active" : ""}" data-m="all">全部</button>` +
    state.months
      .map((m) => `<button class="seg-btn ${state.selectedMonth === m.month ? "active" : ""}" data-m="${m.month}">${m.month.slice(2)}</button>`)
      .join("");
  sw.querySelectorAll("button").forEach((b) => {
    b.addEventListener("click", () => selectMonth(b.dataset.m));
  });
}

async function selectMonth(month) {
  state.selectedMonth = month;
  state.orderPage = 1;
  state.ledgerPage = 1;

  const bar = document.getElementById("activeFilterBar");
  if (month !== "all") {
    const m = state.months.find((x) => x.month === month);
    document.getElementById("activeFilterText").textContent =
      `已下钻至 ${month}：成交 ${m?.completed_orders || 0} 单｜销售额 ${fmtMoney(m?.sales_amount)}｜净利润 ${fmtMoney(m?.profit_amount)}（毛利率 ${m?.margin_pct}%）`;
    bar.classList.add("show");
  } else {
    bar.classList.remove("show");
  }

  document.getElementById("ordMonth").value = month;
  document.getElementById("ledMonth").value = month;
  document.querySelectorAll("#dailyMonthSwitch button").forEach((b) => {
    b.classList.toggle("active", b.dataset.m === month);
  });

  renderMonthlyTable();
  const [daily, products] = await Promise.all([
    apiGet(`/api/daily?month=${encodeURIComponent(month)}`),
    apiGet(`/api/products?month=${encodeURIComponent(month)}`),
  ]);
  state.dailyData = daily;
  state.productsData = products;
  renderDailyChart();
  renderProductChart();
  renderRhythmChart();
  await Promise.all([loadOrdersTable(), loadLedgerTable()]);
}

async function loadAll() {
  const [overview, monthlyRes, daily, products, withdrawals] = await Promise.all([
    apiGet("/api/overview"),
    apiGet("/api/monthly"),
    apiGet("/api/daily?month=all"),
    apiGet("/api/products?month=all"),
    apiGet("/api/withdrawals"),
  ]);
  state.overview = overview;
  state.months = monthlyRes.months || [];
  state.dailyData = daily;
  state.productsData = products;
  state.withdrawalsData = withdrawals;

  populateMonthSelectors();
  renderOverview();
  renderMonthlyChart();
  renderMonthlyTable();
  renderDailyChart();
  renderProductChart();
  renderRhythmChart();
  renderWithdrawalsTable();
  renderCatalogTable();
  await Promise.all([loadOrdersTable(), loadLedgerTable()]);
}

function bindEvents() {
  // Monthly chart mode
  document.querySelectorAll("#monthlyChartMode button").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#monthlyChartMode button").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.monthlyChartMode = btn.dataset.mode;
      renderMonthlyChart();
    });
  });

  // Product metric switch
  document.querySelectorAll("#productMetricSwitch button").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#productMetricSwitch button").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.productMetric = btn.dataset.metric;
      renderProductChart();
    });
  });

  // Rhythm switch
  document.querySelectorAll("#rhythmSwitch button").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#rhythmSwitch button").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.rhythmMode = btn.dataset.rhythm;
      renderRhythmChart();
    });
  });

  document.getElementById("clearMonthFilter").addEventListener("click", () => selectMonth("all"));

  // Explorer tabs
  document.querySelectorAll("#explorerTabs .tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#explorerTabs .tab-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      const tab = btn.dataset.tab;
      ["orders", "ledger", "withdrawals", "catalog"].forEach((t) => {
        document.getElementById(`pane-${t}`).classList.toggle("hidden", t !== tab);
      });
    });
  });

  // Orders filters
  ["ordMonth", "ordStatus", "ordCategory", "ordSort"].forEach((id) => {
    document.getElementById(id).addEventListener("change", () => {
      state.orderPage = 1;
      loadOrdersTable();
    });
  });
  let searchTimer;
  document.getElementById("ordSearch").addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      state.orderPage = 1;
      loadOrdersTable();
    }, 250);
  });
  document.getElementById("ordPrev").addEventListener("click", () => {
    if (state.orderPage > 1) {
      state.orderPage--;
      loadOrdersTable();
    }
  });
  document.getElementById("ordNext").addEventListener("click", () => {
    state.orderPage++;
    loadOrdersTable();
  });

  // Ledger filters
  ["ledMonth", "ledStatus", "ledType"].forEach((id) => {
    document.getElementById(id).addEventListener("change", () => {
      state.ledgerPage = 1;
      loadLedgerTable();
    });
  });
  document.getElementById("ledPrev").addEventListener("click", () => {
    if (state.ledgerPage > 1) {
      state.ledgerPage--;
      loadLedgerTable();
    }
  });
  document.getElementById("ledNext").addEventListener("click", () => {
    state.ledgerPage++;
    loadLedgerTable();
  });

  // Toggle account mask
  document.getElementById("toggleAccountMask").addEventListener("click", (e) => {
    state.showFullAccount = !state.showFullAccount;
    e.target.textContent = state.showFullAccount ? "隐藏收款账号" : "显示完整收款账号";
    renderWithdrawalsTable();
  });

  // Sync from ego lite button
  document.getElementById("syncBtn").addEventListener("click", async () => {
    const btn = document.getElementById("syncBtn");
    const txt = document.getElementById("syncBtnText");
    btn.disabled = true;
    txt.textContent = "正在从 ego lite 同步…";
    showToast("正在通过 ego lite 拉取最新订单与流水，请稍候…", 6000);
    try {
      const res = await fetch("/api/sync", { method: "POST" });
      const data = await res.json();
      if (!res.ok || !data.ok) {
        throw new Error(data.error || "同步失败");
      }
      await loadAll();
      showToast("同步完成！数据库与看板已更新为最新数据。");
    } catch (err) {
      const msg = String(err?.message || err);
      if (/Failed to fetch|NetworkError|Load failed/i.test(msg)) {
        showToast("同步失败：本地看板服务未启动（127.0.0.1:8765 已断开），请先双击「启动看板.bat」后再点同步。", 7000);
      } else {
        showToast("同步失败：" + msg, 6000);
      }
    } finally {
      btn.disabled = false;
      txt.textContent = "从 ego lite 同步最新数据";
    }
  });

  window.addEventListener("resize", () => {
    Object.values(state.charts).forEach((c) => c && c.resize());
  });
}

bindEvents();
loadAll().catch((e) => {
  console.error(e);
  showToast("数据加载失败：" + e.message, 5000);
});
