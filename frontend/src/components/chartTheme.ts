/* eslint-disable @typescript-eslint/no-explicit-any -- ECharts options are untyped JSON */

/** Theme colours as `rgb()` strings, which ECharts can parse (it cannot read `oklch` or CSS variables). */
export interface ChartColors {
  /** The strongest chart colour of the theme. */
  primary: string;
  card: string;
  text: string;
  muted: string;
  border: string;
}

/** `amount` of `a`, the rest `b`. Both are `rgb(r, g, b)`. */
export function mix(a: string, b: string, amount: number): string {
  const [x, y] = [a, b].map((c) =>
    c.startsWith('#') ? [1, 3, 5].map((i) => parseInt(c.slice(i, i + 2), 16)) : c.match(/[\d.]+/g)!.map(Number),
  );
  return `rgb(${x.map((v, i) => Math.round(v * amount + y[i] * (1 - amount))).join(', ')})`;
}

/** The primary colour, then lighter shades of it for charts with several series or slices. */
export function shades(colors: ChartColors, base = colors.primary): string[] {
  return [1, 0.72, 0.52, 0.36, 0.86, 0.62, 0.44, 0.28].map((amount) => mix(base, colors.card, amount));
}

const list = (value: any): any[] => (Array.isArray(value) ? value : value ? [value] : []);

/**
 * Repaints any chart option (ours, the server's or generated Python's) in the selected theme.
 * Colours inside the option are replaced; only `userColor`, set by "make it red", wins over the theme.
 */
export function themeOption(option: any, colors: ChartColors): any {
  const base: string = option.userColor ?? colors.primary;
  const palette = shades(colors, base);
  const series = list(option.series);
  const label = { color: colors.muted };
  const line = { lineStyle: { color: colors.border } };
  // The name of a vertical axis goes above it, where long numbers cannot run into it.
  const axis = (value: any, vertical = false) => {
    const styled = list(value).map((a) => ({
      ...a,
      ...(vertical && a.name && { nameLocation: 'end', nameGap: 14 }),
      axisLabel: { hideOverlap: true, ...a.axisLabel, ...label },
      nameTextStyle: { ...a.nameTextStyle, ...label, ...(vertical && { align: 'left' }) },
      axisLine: { ...a.axisLine, ...line },
      splitLine: { ...a.splitLine, ...line },
    }));
    return Array.isArray(value) ? styled : styled[0];
  };

  const paint = (item: any, color: string | undefined) => {
    const next = { ...item, itemStyle: { ...item.itemStyle, color } };
    if (item.lineStyle || item.type === 'line') next.lineStyle = { ...item.lineStyle, color };
    if (item.areaStyle) next.areaStyle = { ...item.areaStyle, color, opacity: 0.18 };
    if (Array.isArray(item.data)) {
      next.data = item.data.map((d: any) => {
        if (!d?.itemStyle) return d;
        const { color: _drop, ...itemStyle } = d.itemStyle;
        return { ...d, itemStyle };
      });
    }
    return next;
  };

  const themed = series.map((item, i) => {
    if (item.type === 'heatmap') {
      const data = list(item.data).map((d: any) => {
        const value: number[] = Array.isArray(d) ? d : d.value;
        // Text on a strong fill takes the card colour, so it stays readable.
        return { value, label: { color: Math.abs(value[2]) > 0.55 ? colors.card : colors.text } };
      });
      return { ...item, data, label: { show: data.length <= 100, formatter: ({ value }: any) => Number(value[2]).toFixed(2) } };
    }
    // Pie slices take their colours from the palette.
    if (item.type === 'pie') return { ...paint(item, undefined), label: { ...item.label, color: colors.text } };
    return paint(item, palette[i % palette.length]);
  });

  const heat = series.some((item) => item.type === 'heatmap');
  return {
    ...option,
    backgroundColor: 'transparent',
    color: palette,
    textStyle: { ...option.textStyle, ...label },
    series: themed,
    ...(option.xAxis && { xAxis: axis(option.xAxis) }),
    ...(option.yAxis && { yAxis: axis(option.yAxis, true) }),
    ...(option.legend && { legend: { ...option.legend, textStyle: label } }),
    ...(option.title && { title: list(option.title).map((t) => ({ ...t, textStyle: { color: colors.text } })) }),
    ...(option.visualMap && {
      visualMap: list(option.visualMap).map((v) => ({
        ...v,
        textStyle: label,
        // Positive values are the theme colour, negative ones neutral grey.
        inRange: { ...v.inRange, color: heat ? [colors.muted, mix(colors.border, colors.card, 0.6), base] : [mix(base, colors.card, 0.2), base] },
      })),
    }),
    tooltip: {
      renderMode: 'richText', // keeps values from the file from being read as HTML
      ...(option.tooltip as object),
      backgroundColor: colors.card,
      borderColor: colors.border,
      textStyle: { color: colors.text },
    },
  };
}
