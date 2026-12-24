import { expect, it } from 'vitest';

import { parseRichText } from './parseRichText';

const plain = (text: string) => ({ text, bold: false });

it('reads bold text and lists', () => {
  expect(parseRichText('**North** leads with 5.\n\n- South: **2**\n- West: 1')).toEqual([
    { list: false, lines: [[{ text: 'North', bold: true }, plain(' leads with 5.')]] },
    { list: true, lines: [[plain('South: '), { text: '2', bold: true }], [plain('West: 1')]] },
  ]);
});

it('leaves everything else as text', () => {
  const text = '2 ** 3 is 8, -5 is not a list, <b>not HTML</b>, [not a link](https://example.com)';
  expect(parseRichText(text)).toEqual([{ list: false, lines: [[plain(text)]] }]);
});

it('keeps the lines of a paragraph together', () => {
  expect(parseRichText('one\ntwo\n\nthree').map((block) => block.lines.length)).toEqual([2, 1]);
});
