import { expect, test } from 'vitest';

import { themeOption } from './chartTheme';

const colors = { primary: 'rgb(1, 24, 63)', card: 'rgb(255, 255, 255)', text: 'rgb(0, 0, 0)', muted: 'rgb(90, 90, 90)', border: 'rgb(220, 220, 220)' };
const bar = { series: [{ type: 'bar', itemStyle: { color: '#ff0000' }, data: [{ value: 1, itemStyle: { color: 'green' } }] }] };

test('server colours are replaced by the theme primary', () => {
  const [series] = themeOption(bar, colors).series;
  expect(series.itemStyle.color).toBe(colors.primary);
  expect(series.data[0].itemStyle.color).toBeUndefined();
});

test('a colour the user asked for wins over the theme', () => {
  expect(themeOption({ ...bar, userColor: '#b5523b' }, colors).color[0]).toBe('rgb(181, 82, 59)');
});

test('the name of a vertical axis sits above it', () => {
  const { xAxis, yAxis } = themeOption({ xAxis: { name: 'region', nameLocation: 'middle' }, yAxis: { name: 'revenue', nameLocation: 'middle' }, series: [] }, colors);
  expect([xAxis.nameLocation, yAxis.nameLocation]).toEqual(['middle', 'end']);
});
