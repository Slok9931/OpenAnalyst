import { expect, it } from 'vitest';

import { readEvents, toPatch } from './ask';

it('reads events split across chunks', async () => {
  const chunks = ['event: stage\ndata: {"stage":"run', 'ning"}\n\nevent: answer\ndata: {"text":"Hi"}\n\n'];
  const body = new ReadableStream({
    start(controller) {
      chunks.forEach((chunk) => controller.enqueue(new TextEncoder().encode(chunk)));
      controller.close();
    },
  });
  const patches: object[] = [];

  await readEvents(new Response(body), (name, data) => patches.push(toPatch(name, data)));

  expect(patches).toEqual([{ stage: 'running' }, { answer: 'Hi' }]);
});
