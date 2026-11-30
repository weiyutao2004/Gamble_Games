/* ============================================================
   charts.js —— 零依赖 Canvas 图表工具（研究模块用）
   ------------------------------------------------------------
   drawLineChart(canvas, labels, series, opts)
       折线图：series=[{name, values:[..], color?, dashed?}]
       opts: { yLabel, hline:{value,label,color} }
   drawBarChart(canvas, labels, values, opts)
       柱状图（带数值标注）：opts: { color, yLabel }
   特性：devicePixelRatio 高清适配、自动量程、网格与图例。
   ============================================================ */

const CHART_COLORS = ["#4da3ff", "#ffd34d", "#7ee08f", "#ff8787", "#c792ea"];

function _chartSetup(canvas, height, opts) {
    const dpr = window.devicePixelRatio || 1;
    const maxW = (opts && opts.maxWidth) || 760;   // 固定最大宽度，避免在宽屏下被横向拉长
    const raw = Math.max(220, canvas.parentElement?.clientWidth || maxW);
    const width = Math.min(raw, maxW);
    canvas.width = width * dpr;
    canvas.height = height * dpr;
    canvas.style.width = width + "px";
    canvas.style.height = height + "px";
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return { ctx, width, height };
}

function _niceTicks(min, max, count) {
    if (min === max) { min -= 1; max += 1; }
    const step0 = (max - min) / count;
    const mag = Math.pow(10, Math.floor(Math.log10(step0)));
    const norm = step0 / mag;
    const step = (norm >= 5 ? 5 : norm >= 2 ? 2 : 1) * mag;
    const start = Math.ceil(min / step) * step;
    const ticks = [];
    for (let v = start; v <= max + step * 1e-9; v += step) ticks.push(v);
    return ticks;
}

function _frame(ctx, w, h, pad) {
    ctx.clearRect(0, 0, w, h);
    ctx.fillStyle = "#12161d";
    ctx.fillRect(0, 0, w, h);
    ctx.strokeStyle = "#2a3140";
    ctx.strokeRect(pad.left, pad.top, w - pad.left - pad.right, h - pad.top - pad.bottom);
}

/* ---------------- 折线图 ---------------- */
function drawLineChart(canvas, labels, series, opts = {}) {
    const H = opts.height || 280;
    const { ctx, width: W } = _chartSetup(canvas, H, opts);
    const pad = { left: 60, right: 18, top: opts.legend === false ? 18 : 30, bottom: 42 };
    const pw = W - pad.left - pad.right, ph = H - pad.top - pad.bottom;

    let vals = series.flatMap((s) => s.values).filter((v) => Number.isFinite(v));
    if (opts.hline && Number.isFinite(opts.hline.value)) vals.push(opts.hline.value);
    if (!vals.length) return;
    let ymin = Math.min(...vals), ymax = Math.max(...vals);
    const margin = (ymax - ymin) * 0.12 || Math.abs(ymax) * 0.1 || 1;
    ymin -= margin; ymax += margin;

    const xOf = (i) => pad.left + (pw * i) / Math.max(1, labels.length - 1);
    const yOf = (v) => pad.top + ph * (1 - (v - ymin) / (ymax - ymin));

    _frame(ctx, W, H, pad);

    // Y 网格与刻度
    ctx.font = "11px sans-serif";
    ctx.fillStyle = "#8a93a6";
    ctx.strokeStyle = "#232b38";
    for (const t of _niceTicks(ymin, ymax, 5)) {
        const y = yOf(t);
        ctx.beginPath(); ctx.moveTo(pad.left, y); ctx.lineTo(W - pad.right, y); ctx.stroke();
        ctx.textAlign = "right";
        ctx.fillText((opts.formatY ? opts.formatY(t) : String(Math.round(t * 100) / 100)), pad.left - 6, y + 4);
    }
    if (opts.yLabel) {
        ctx.save(); ctx.translate(14, pad.top + ph / 2); ctx.rotate(-Math.PI / 2);
        ctx.textAlign = "center"; ctx.fillText(opts.yLabel, 0, 0); ctx.restore();
    }

    // X 标签（过多时隔一显示）
    ctx.textAlign = "center";
    const skip = Math.ceil(labels.length / 10);
    labels.forEach((lb, i) => {
        if (i % skip === 0 || i === labels.length - 1)
            ctx.fillText(lb, xOf(i), H - pad.bottom + 16);
    });

    // 理论参考线
    if (opts.hline && Number.isFinite(opts.hline.value)) {
        const y = yOf(opts.hline.value);
        ctx.save();
        ctx.setLineDash([6, 4]); ctx.strokeStyle = opts.hline.color || "#ff8787";
        ctx.beginPath(); ctx.moveTo(pad.left, y); ctx.lineTo(W - pad.right, y); ctx.stroke();
        ctx.setLineDash([]);
        ctx.fillStyle = opts.hline.color || "#ff8787"; ctx.textAlign = "right";
        ctx.fillText(opts.hline.label || "", W - pad.right - 4, y - 5);
        ctx.restore();
    }

    // 各系列折线
    series.forEach((s, si) => {
        const color = s.color || CHART_COLORS[si % CHART_COLORS.length];
        ctx.strokeStyle = color; ctx.lineWidth = 2;
        if (s.dashed) ctx.setLineDash([5, 3]);
        ctx.beginPath();
        s.values.forEach((v, i) => {
            const x = xOf(i), y = yOf(v);
            if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        });
        ctx.stroke(); ctx.setLineDash([]);
        ctx.fillStyle = color;
        s.values.forEach((v, i) => {
            ctx.beginPath(); ctx.arc(xOf(i), yOf(v), 3, 0, Math.PI * 2); ctx.fill();
        });
    });

    if (opts.legend === false) return;
    // 图例
    ctx.font = "12px sans-serif";
    let lx = pad.left + 4;
    series.forEach((s, si) => {
        const color = s.color || CHART_COLORS[si % CHART_COLORS.length];
        ctx.fillStyle = color; ctx.fillRect(lx, 8, 12, 4);
        ctx.fillStyle = "#cfd5e0"; ctx.textAlign = "left";
        ctx.fillText(s.name, lx + 16, 13);
        lx += 16 + ctx.measureText(s.name).width + 18;
    });
    if (opts.hline && opts.hline.label) {
        ctx.fillStyle = opts.hline.color || "#ff8787";
        ctx.fillRect(lx, 8, 12, 4);
        ctx.fillStyle = "#cfd5e0";
        ctx.fillText(tr`理论 ${opts.hline.label}`, lx + 16, 13);
    }
}
/* ---------------- 柱状图 ---------------- */
function drawBarChart(canvas, labels, values, opts = {}) {
    const H = opts.height || 280;
    const { ctx, width: W } = _chartSetup(canvas, H, opts);
    const pad = { left: 60, right: 18, top: 30, bottom: 42 };
    const pw = W - pad.left - pad.right, ph = H - pad.top - pad.bottom;
    const color = opts.color || "#4da3ff";

    const min = Math.min(...values, 0);
    const max = Math.max(...values, 0);
    const margin = (max - min) * 0.15 || 1;
    const vmin = min < 0 ? min - margin : 0;
    const vmax = max > 0 || min === 0 ? max + margin : 0;
    const yOf = (v) => pad.top + ph * (1 - (v - vmin) / (vmax - vmin));
    const zero = yOf(0);
    const bw = pw / Math.max(1, values.length);

    _frame(ctx, W, H, pad);

    // Y 刻度
    ctx.font = "11px sans-serif"; ctx.fillStyle = "#8a93a6";
    for (const t of _niceTicks(vmin, vmax, 4)) {
        const y = yOf(t);
        ctx.strokeStyle = "#232b38";
        ctx.beginPath(); ctx.moveTo(pad.left, y); ctx.lineTo(W - pad.right, y); ctx.stroke();
        ctx.textAlign = "right";
        ctx.fillText(String(t), pad.left - 6, y + 4);
    }
    if (opts.yLabel) {
        ctx.save(); ctx.translate(14, pad.top + ph / 2); ctx.rotate(-Math.PI / 2);
        ctx.textAlign = "center"; ctx.fillText(opts.yLabel, 0, 0); ctx.restore();
    }

    values.forEach((v, i) => {
        const y = yOf(v);
        const x = pad.left + bw * i + bw * 0.15;
        ctx.fillStyle = color;
        ctx.fillRect(x, Math.min(zero, y), bw * 0.7, Math.abs(zero - y));
        if (values.length <= 20) {          // 数量不多时标注数值
            ctx.fillStyle = "#e8e8ea"; ctx.textAlign = "center";
            ctx.fillText(String(v), x + bw * 0.35, y + (v < 0 ? 12 : -4));
        }
        ctx.fillStyle = "#8a93a6"; ctx.textAlign = "center";
        const skip = Math.ceil(labels.length / 16);
        if (i % skip === 0) ctx.fillText(labels[i], x + bw * 0.35, H - pad.bottom + 16);
    });
}

