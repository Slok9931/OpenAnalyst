import { request } from './ask';

/** The name the server chose, from a Content-Disposition header. */
export function fileName(header: string | null, fallback: string): string {
  const encoded = /filename\*=UTF-8''([^;]+)/.exec(header ?? '')?.[1];
  return encoded ? decodeURIComponent(encoded) : fallback;
}

/** Fetch a file with the access token, which a plain link cannot send, and save it. */
export async function download(path: string, fallback: string): Promise<void> {
  const response = await request(path);
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement('a');
  link.href = url;
  link.download = fileName(response.headers.get('Content-Disposition'), fallback);
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
