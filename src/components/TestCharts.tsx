'use client';

import type { EChartsOption } from 'echarts';
import { useMemo } from 'react';
import { baseAxis, baseTooltip, Chart, chartThemeColors } from './Chart';
import { useApp } from './AppProvider';
import { ols } from '@/core/engine/safeMath';
import type { RunTestResult, TestSpec } from '@/core/types';

export function TestChart({ test, result }: { test: TestSpec; result?: RunTestResult }) {
  const { theme, t } = useApp();
  const c = chartThemeColors(theme);
  const axis = baseAxis(c);

  const option = useMemo<any>(() => {
    if (!result || result.status === 'INCOMPLETE') return null;
    const o = result.outputs as Record<string, number | number[]>;
    const n = (k: string, fb = NaN) => (typeof o[k] === 'number' ? (o[k] as number) : fb);
    const arr = (k: string) => (Array.isArray(o[k]) ? (o[k] as number[]) : []);
    const raw = result.rawInputs as Record<string, unknown>;
    const rawArr = (k: string) =>
      Array.isArray(raw[k])
        ? (raw[k] as unknown[]).map((x) => Number(x)).filter((x) => Number.isFinite(x))
        : [];

    switch (test.chart) {
      case 'flow': {
        // T02 is ten replicates at each of 1.000 / 1.500 / 2.000 mL/min. The chart shows the
        // mean against the accepted band, and carries %RSD on the second axis: an instrument
        // can be perfectly accurate on average while wandering, and that is a failure too.
        const labels = ['1.000', '1.500', '2.000'];
        const keys = ['p1000', 'p1500', 'p2000'];
        const means = keys.map((k) => n(`mean_${k}`));
        const rsd = keys.map((k) => n(`rsd_${k}`));
        const acc = keys.map((k) => n(`acc_${k}`));
        const nominal = [1, 1.5, 2];
        const applied = result.metricEvaluations.find((m) => m.metricKey === 'max_abs_error');
        const boundMatch = /≤\s*([0-9.]+)/.exec(applied?.limitText ?? '');
        const tolerancePct = boundMatch ? Number(boundMatch[1]) : NaN;
        const upperBand = nominal.map((v) => Number.isFinite(tolerancePct) ? Number((v * (1 + tolerancePct / 100)).toFixed(4)) : null);
        const lowerBand = nominal.map((v) => Number.isFinite(tolerancePct) ? Number((v * (1 - tolerancePct / 100)).toFixed(4)) : null);
        return {
          tooltip: { trigger: 'axis', ...baseTooltip },
          grid: { left: 56, right: 56, top: 30, bottom: 40 },
          legend: { top: 0, textStyle: { color: c.axis, fontSize: 10.5 } },
          xAxis: {
            type: 'category',
            data: labels,
            ...axis,
            name: t('التدفق المضبوط mL/min', 'Set mL/min'),
            nameLocation: 'middle',
            nameGap: 24,
            nameTextStyle: { color: c.axis, fontSize: 10 },
          },
          yAxis: [
            { type: 'value', ...axis, name: t('المتوسط mL/min', 'Mean mL/min') },
            { type: 'value', ...axis, name: t('النسبة %', '%'), splitLine: { show: false } },
          ],
          series: [
            {
              name: t('المتوسط المقاس', 'Measured mean'),
              type: 'bar',
              data: means.map((x) => (Number.isFinite(x) ? Number(x.toFixed(4)) : null)),
              itemStyle: { color: c.brand },
              barWidth: '34%',
            },
            {
              name: t('الحد الأعلى المطبق', 'Applied upper limit'),
              type: 'line',
              data: upperBand,
              symbol: 'none',
              lineStyle: { width: 1.4, type: 'dashed', color: c.fail },
              itemStyle: { color: c.fail },
            },
            {
              name: t('الحد الأدنى المطبق', 'Applied lower limit'),
              type: 'line',
              data: lowerBand,
              symbol: 'none',
              lineStyle: { width: 1.4, type: 'dashed', color: c.fail },
              itemStyle: { color: c.fail },
            },
            {
              name: t('الدقة %', '%accuracy'),
              type: 'scatter',
              yAxisIndex: 1,
              data: acc.map((x) => (Number.isFinite(x) ? Number(x.toFixed(3)) : null)),
              symbolSize: 8,
              itemStyle: { color: c.accent },
            },
            {
              name: t('%RSD', '%RSD'),
              type: 'scatter',
              yAxisIndex: 1,
              data: rsd.map((x) => (Number.isFinite(x) ? Number(x.toFixed(3)) : null)),
              symbolSize: 8,
              symbol: 'diamond',
              itemStyle: { color: c.grid },
            },
          ],
        } as EChartsOption;
      }
      case 'gradient': {
        const actual = [10, 50, 90].map((lvl) => Number((o[`actual_${lvl}`] as number)?.toFixed?.(3) ?? NaN));
        const dev = [10, 50, 90].map((lvl) => Number((o[`dev_${lvl}`] as number)?.toFixed?.(3) ?? NaN));
        return {
          tooltip: { trigger: 'axis', ...baseTooltip },
          legend: { top: 0, textStyle: { color: c.axis, fontSize: 10.5 } },
          grid: { left: 54, right: 30, top: 30, bottom: 38 },
          xAxis: { type: 'category', data: ['10%', '50%', '90%'], ...axis },
          yAxis: [
            { type: 'value', ...axis, name: t('النسبة الفعلية %', 'Actual %') },
            { type: 'value', ...axis, name: t('الانحراف %', 'Deviation %'), splitLine: { show: false } },
          ],
          series: [
            {
              name: t('البرنامج المضبوط', 'Programmed'),
              type: 'line',
              data: [10, 50, 90],
              lineStyle: { width: 1.5, type: 'dashed', color: c.grid },
              itemStyle: { color: c.grid },
              symbol: 'none',
            },
            {
              name: t('المقاس', 'Measured'),
              type: 'line',
              data: actual,
              symbolSize: 7,
              lineStyle: { width: 2.5, color: c.brand },
              itemStyle: { color: c.brand },
            },
            {
              name: t('الانحراف', 'Deviation'),
              type: 'bar',
              yAxisIndex: 1,
              data: dev,
              itemStyle: { color: (p: any) => (Math.abs(Number(p.value)) > 2 ? c.fail : c.accent) },
              barWidth: '22%',
            },
          ],
        } as EChartsOption;
      }
      case 'linearity': {
        const xs = rawArr(test.code === 'T10' ? 'concs' : 'volumes');
        const ys = rawArr(test.code === 'T10' ? 'heights' : 'linearity_areas');
        if (xs.length < 2) return null;
        const fit = ols(xs, ys);
        const xMin = Math.min(...xs);
        const xMax = Math.max(...xs);
        return {
          tooltip: { trigger: 'axis', ...baseTooltip },
          legend: { top: 0, textStyle: { color: c.axis, fontSize: 10.5 } },
          grid: { left: 60, right: 30, top: 30, bottom: 38 },
          xAxis: { type: 'value', ...axis, name: test.code === 'T10' ? t('التركيز mg/L', 'Conc. mg/L') : t('الحجم µL', 'Volume µL'), nameLocation: 'middle', nameGap: 24, nameTextStyle: { color: c.axis, fontSize: 10 } },
          yAxis: { type: 'value', ...axis, name: test.code === 'T10' ? 'AU' : 'mAU·s' },
          series: [
            { name: t('القيم المقاسة', 'Measured'), type: 'scatter', data: xs.map((x, i) => [x, ys[i]]), symbolSize: 8, itemStyle: { color: c.brand } },
            {
              name: t('انحدار OLS', 'OLS fit'),
              type: 'line',
              data: [xMin, xMax].map((x) => [x, Number((fit.slope * x + fit.intercept).toFixed(6))]),
              lineStyle: { width: 2, color: c.accent },
              itemStyle: { color: c.accent },
              symbol: 'none',
            },
          ],
          graphic: [
            {
              type: 'text',
              right: 12,
              top: 26,
              style: {
                text: `R² = ${fit.r2.toFixed(5)}\ny = ${fit.slope.toExponential(3)}x ${fit.intercept >= 0 ? '+' : '−'} ${Math.abs(fit.intercept).toExponential(2)}`,
                fontSize: 10,
                fill: c.text,
                fontFamily: 'ui-monospace, monospace',
              },
            },
          ],
        } as EChartsOption;
      }
      case 'residual': {
        const xs = rawArr('concs');
        const ys = rawArr('heights');
        if (xs.length < 2) return null;
        const fit = ols(xs, ys);
        return {
          tooltip: { trigger: 'axis', ...baseTooltip },
          grid: { left: 58, right: 26, top: 20, bottom: 38 },
          xAxis: { type: 'category', data: xs.map(String), ...axis },
          yAxis: { type: 'value', ...axis, name: t('البواقي', 'Residuals') },
          series: [
            {
              type: 'bar',
              data: fit.residuals.map((r) => Number(r.toFixed(6))),
              itemStyle: { color: c.accent },
              barWidth: '40%',
            },
          ],
        } as EChartsOption;
      }
      case 'wavelength': {
        const readings = rawArr('measured_wavelengths');
        const crm = Number(raw.crm_wavelength ?? NaN);
        if (readings.length === 0 || !Number.isFinite(crm)) return null;
        return {
          tooltip: { trigger: 'axis', ...baseTooltip },
          grid: { left: 58, right: 28, top: 24, bottom: 40 },
          xAxis: { type: 'category', data: readings.map((_, i) => `#${i + 1}`), ...axis, name: t('القراءة', 'Reading') },
          yAxis: { type: 'value', ...axis, name: 'nm', scale: true },
          series: [{
            name: t('الطول الموجي المقاس', 'Measured wavelength'),
            type: 'line',
            data: readings,
            symbolSize: 7,
            lineStyle: { width: 2, color: c.brand },
            itemStyle: { color: c.brand },
            markLine: { silent: true, symbol: 'none', data: [{ yAxis: crm, lineStyle: { color: c.accent, type: 'dashed' }, label: { formatter: `CRM ${crm} nm`, color: c.accent } }] },
          }],
        } as EChartsOption;
      }
      case 'spectrum': {
        // A spectrum must come from raw instrument scan data. Never synthesize a curve
        // from peak/valley landmarks; without a raw scan there is intentionally no chart.
        const wavelengths = rawArr('wavelengths');
        const absorbances = rawArr('absorbances');
        if (wavelengths.length < 2 || wavelengths.length !== absorbances.length) return null;
        return {
          tooltip: { trigger: 'axis', ...baseTooltip },
          grid: { left: 58, right: 28, top: 24, bottom: 40 },
          xAxis: { type: 'value', ...axis, name: 'nm' },
          yAxis: { type: 'value', ...axis, name: 'AU' },
          series: [{ type: 'line', data: wavelengths.map((x, i) => [x, absorbances[i]]), showSymbol: false, lineStyle: { width: 2, color: c.brand } }],
        } as EChartsOption;
      }
      case 'repeatability': {
        const rts = rawArr('rt_values');
        const areas = rawArr('areas');
        if (!rts.length) {
          const bl = rawArr('baseline');
          if (!bl.length) return null;
          const mean = bl.reduce((a, b) => a + b, 0) / bl.length;
          const sd = Math.sqrt(bl.reduce((a, b) => a + (b - mean) ** 2, 0) / Math.max(1, bl.length - 1));
          return {
            tooltip: { trigger: 'axis', ...baseTooltip },
            grid: { left: 58, right: 26, top: 24, bottom: 38 },
            xAxis: { type: 'category', data: bl.map((_, i) => String(i + 1)), ...axis, name: t('الفترة (30 ث)', 'Segment (30 s)'), nameLocation: 'middle', nameGap: 24, nameTextStyle: { color: c.axis, fontSize: 10 } },
            yAxis: { type: 'value', ...axis, name: 'mAU' },
            series: [
              {
                type: 'line',
                data: bl,
                showSymbol: false,
                lineStyle: { width: 1.8, color: c.brand },
                markLine: {
                  silent: true,
                  symbol: 'none',
                  data: [
                    { yAxis: mean, lineStyle: { color: c.grid, type: 'dashed' }, label: { formatter: t('المتوسط', 'Mean'), fontSize: 9, color: c.axis } },
                    { yAxis: mean + 2 * sd, lineStyle: { color: c.accent, type: 'dashed' }, label: { formatter: '+2SD', fontSize: 9, color: c.accent } },
                    { yAxis: mean - 2 * sd, lineStyle: { color: c.accent, type: 'dashed' }, label: { formatter: '−2SD', fontSize: 9, color: c.accent } },
                  ],
                },
              },
            ],
          } as EChartsOption;
        }
        const mean = rts.reduce((a, b) => a + b, 0) / Math.max(1, rts.length);
        return {
          tooltip: { trigger: 'axis', ...baseTooltip },
          legend: { top: 0, textStyle: { color: c.axis, fontSize: 10.5 } },
          grid: { left: 58, right: 50, top: 30, bottom: 38 },
          xAxis: { type: 'category', data: rts.map((_, i) => `#${i + 1}`), ...axis, name: t('رقم الحقنة', 'Injection'), nameLocation: 'middle', nameGap: 24, nameTextStyle: { color: c.axis, fontSize: 10 } },
          yAxis: [
            { type: 'value', ...axis, name: t('زمن الاستبقاء', 'RT (min)'), scale: true },
            { type: 'value', ...axis, name: t('المساحة', 'Area'), splitLine: { show: false }, scale: true },
          ],
          series: [
            {
              name: 'RT',
              type: 'line',
              data: rts.map((x) => Number(x.toFixed(3))),
              symbolSize: 6,
              lineStyle: { width: 2, color: c.brand },
              itemStyle: { color: c.brand },
              markLine: { silent: true, symbol: 'none', data: [{ yAxis: Number(mean.toFixed(3)), lineStyle: { color: c.grid, type: 'dashed' } }] },
            },
            {
              name: t('المساحة', 'Area'),
              type: 'line',
              yAxisIndex: 1,
              data: areas.map((x) => Number(x.toFixed(1))),
              symbolSize: 6,
              lineStyle: { width: 2, color: c.accent },
              itemStyle: { color: c.accent },
            },
          ],
        } as EChartsOption;
      }
      case 'temperature': {
        const setSeries = rawArr('t_set');
        const displaySeries = rawArr('t_display');
        const rawReference = rawArr('t_ref_raw');
        if (setSeries.length && displaySeries.length && rawReference.length) {
          const offset = Number(raw.ref_offset ?? 0);
          const refSeries = rawReference.map((x) => x + offset);
          const categories = setSeries.map((x) => `${x}°C`);
          return {
            tooltip: { trigger: 'axis', ...baseTooltip },
            legend: { top: 0, textStyle: { color: c.axis, fontSize: 10.5 } },
            grid: { left: 58, right: 24, top: 30, bottom: 40 },
            xAxis: { type: 'category', data: categories, ...axis },
            yAxis: { type: 'value', ...axis, name: '°C', scale: true },
            series: [
              { name: t('المضبوط', 'Set'), type: 'line', data: setSeries, symbolSize: 6, lineStyle: { color: c.grid, type: 'dashed' } },
              { name: t('شاشة الجهاز', 'Display'), type: 'line', data: displaySeries, symbolSize: 6, lineStyle: { color: c.brand } },
              { name: t('المرجع المصحح', 'Corrected reference'), type: 'line', data: refSeries, symbolSize: 6, lineStyle: { color: c.accent } },
            ],
          } as EChartsOption;
        }
        const set = Number(raw.t_set ?? NaN);
        const ref = n('t_ref_corrected', NaN);
        const err = n('error_abs', NaN);
        const disp = n('t_display', NaN);
        const cats = ['Set', 'Display', 'Reference'];
        const vals = [set, disp, ref].map((x) => (Number.isFinite(x) ? Number(x.toFixed(3)) : null));
        if (!vals.some((v) => v !== null)) return null;
        return {
          tooltip: { trigger: 'axis', ...baseTooltip },
          grid: { left: 56, right: 26, top: 24, bottom: 36 },
          xAxis: { type: 'category', data: cats, ...axis },
          yAxis: { type: 'value', ...axis, name: '°C', scale: true },
          series: [
            {
              type: 'bar',
              data: vals,
              barWidth: '42%',
              itemStyle: { color: (p: any) => (p.dataIndex === 2 ? c.accent : c.brand) },
              label: { show: true, position: 'top', fontSize: 10, color: c.text, formatter: (p: any) => (p.value === null ? '—' : String(p.value)) },
            },
          ],
          graphic: Number.isFinite(err)
            ? [{ type: 'text', right: 10, top: 6, style: { text: `|Error| = ${err.toFixed(2)} °C`, fontSize: 10.5, fill: c.text, fontFamily: 'ui-monospace, monospace' } }]
            : [],
        } as EChartsOption;
      }
      case 'bar': {
        /**
         * T01/T03/T05 mix units (nm, mV, MPa, °C, %, mAU) — plotting them on one
         * raw axis would be meaningless. Each metric is therefore expressed as a
         * share of the acceptance limit that was actually applied to it, which
         * is dimensionless and comparable. The raw value stays in the tooltip
         * and in the value label, so nothing is hidden.
         */
        const rows = test.metrics.map((k) => {
          const ev = result.metricEvaluations.find((m) => m.metricKey === k);
          const value = typeof o[k] === 'number' ? (o[k] as number) : null;
          const limit = /[\d.]+/.exec(ev?.limitText ?? '');
          const bound = limit ? Number(limit[0]) : NaN;
          const pct =
            value !== null && Number.isFinite(bound) && bound !== 0
              ? Number(((value / bound) * 100).toFixed(1))
              : null;
          return {
            name: k,
            value: pct,
            raw: value,
            unit: ev?.unit ?? '',
            limitText: ev?.limitText ?? '—',
            ok: ev?.status === 'PASS',
          };
        });
        return {
          tooltip: {
            trigger: 'axis',
            ...baseTooltip,
            formatter: (params: any) => {
              const p = Array.isArray(params) ? params[0] : params;
              const row = rows[p.dataIndex];
              return [
                `<b>${row.name}</b>`,
                `${t('القيمة', 'Value')}: ${row.raw === null ? '—' : `${row.raw} ${row.unit}`}`,
                `${t('الحد المطبق', 'Applied limit')}: ${row.limitText}`,
                `${t('النسبة من الحد', 'Share of limit')}: ${row.value === null ? '—' : `${row.value}%`}`,
              ].join('<br/>');
            },
          },
          grid: { left: 128, right: 46, top: 14, bottom: 40 },
          xAxis: {
            type: 'value',
            ...axis,
            name: t('% من حد القبول المطبق', '% of applied limit'),
            nameLocation: 'middle',
            nameGap: 26,
            nameTextStyle: { color: c.axis, fontSize: 10 },
          },
          yAxis: {
            type: 'category',
            data: rows.map((d) => d.name),
            ...axis,
            axisLabel: { ...(axis as any).axisLabel, fontSize: 9.5, width: 116, overflow: 'truncate' },
          },
          series: [
            {
              type: 'bar',
              data: rows.map((d) => ({
                value: d.value,
                itemStyle: { color: d.ok ? c.brand : c.fail },
              })),
              barWidth: '52%',
              markLine: {
                silent: true,
                symbol: 'none',
                lineStyle: { color: c.fail, type: 'dashed', width: 1.2 },
                label: { formatter: '100%', fontSize: 9.5, color: c.fail },
                data: [{ xAxis: 100 }],
              },
              label: {
                show: true,
                position: 'right',
                fontSize: 9.5,
                color: c.text,
                formatter: (p: any) => {
                  const row = rows[p.dataIndex];
                  if (row?.value === null) return '—';
                  return `${row.raw} ${row.unit}`.trim();
                },
              },
            },
          ],
        } as EChartsOption;
      }
      default:
        return null;
    }
  }, [test, result, c, t, theme]);

  if (!option) {
    return (
      <div className="flex h-[220px] items-center justify-center rounded-lg text-[11.5px]" style={{ background: 'var(--surface-2)', color: 'var(--text-muted)' }}>
        {t('لا توجد بيانات كافية لرسم المخطط', 'Not enough data to render the chart')}
      </div>
    );
  }
  return <Chart option={option} height={280} />;
}
