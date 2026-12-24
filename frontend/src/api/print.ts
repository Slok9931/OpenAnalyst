import { request } from './ask';

/** Open the browser's print dialog, which can save a PDF, for a report from the server. */
export async function printReport(path: string): Promise<void> {
  const html = await (await request(path)).text();
  document.getElementById('print-report')?.remove();
  const frame = document.createElement('iframe');
  frame.id = 'print-report';
  frame.title = 'Report to print';
  // The report holds no script, and the sandbox would not run one.
  frame.setAttribute('sandbox', 'allow-same-origin allow-modals');
  frame.style.cssText = 'position:fixed;right:0;bottom:0;width:0;height:0;border:0';
  frame.srcdoc = html;
  await new Promise((resolve) => {
    frame.onload = resolve;
    document.body.append(frame);
  });
  frame.contentWindow?.focus();
  frame.contentWindow?.print();
}
