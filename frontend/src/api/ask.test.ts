import { expect, it } from 'vitest';

import { readEvents, toPatch } from './ask';

it('reads events split across chunks', async () => {
  const chunks = ['event: stage\ndata: {"stage":"run', 'ning"}\n\nevent: answer\ndata: {"text":"Hi","follow_ups":["More?"]}\n\n'];
  const body = new ReadableStream({
    start(controller) {
      chunks.forEach((chunk) => controller.enqueue(new TextEncoder().encode(chunk)));
      controller.close();
    },
  });
  const patches: object[] = [];

  await readEvents(new Response(body), (name, data) => patches.push(toPatch(name, data)));

  expect(patches).toEqual([{ stage: 'running' }, { answer: 'Hi', followUps: ['More?'] }]);
});

it('keeps the assumptions behind an answer', () => {
  const items = [{ kind: 'filter', text: 'Only rows where "year" = 2024' }];
  expect(toPatch('assumptions', { items })).toEqual({ assumptions: items });
});
