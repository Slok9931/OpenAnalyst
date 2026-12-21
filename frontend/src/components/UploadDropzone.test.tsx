// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { useUploadStore } from '../store/uploadStore';
import { FakeXhr } from '../test/fakeXhr';
import { UploadDropzone } from './UploadDropzone';

beforeEach(() => {
  vi.stubGlobal('XMLHttpRequest', FakeXhr);
  vi.stubGlobal('fetch', async () => new Response('{}'));
  render(
    <QueryClientProvider client={new QueryClient()}>
      <UploadDropzone />
    </QueryClientProvider>,
  );
});

afterEach(() => {
  cleanup();
  FakeXhr.sent = [];
  useUploadStore.setState({ uploads: [] });
  vi.unstubAllGlobals();
});

const drop = (name: string) =>
  fireEvent.drop(screen.getByText('Drop files here or click to choose'), {
    dataTransfer: { files: [new File(['a'], name)] },
  });

it('shows progress, processing and success for a dropped file', async () => {
  drop('sales.csv');
  await waitFor(() => expect(FakeXhr.sent).toHaveLength(1));

  act(() => FakeXhr.sent[0].progress(40));
  expect(screen.getByText('Uploading 40%')).toBeTruthy();
  act(() => FakeXhr.sent[0].progress(100));
  expect(screen.getByText('Processing…')).toBeTruthy();
  act(() => FakeXhr.sent[0].respond(201, { id: '1' }));
  expect(await screen.findByText('Uploaded')).toBeTruthy();
});

it('shows the server error', async () => {
  drop('big.csv');
  await waitFor(() => expect(FakeXhr.sent).toHaveLength(1));

  act(() => FakeXhr.sent[0].respond(413, { error: { message: 'File is too large' } }));

  expect(await screen.findByText('File is too large')).toBeTruthy();
});

it('rejects unsupported files without sending them', () => {
  drop('notes.pdf');

  expect(screen.getByText('Unsupported file type')).toBeTruthy();
  expect(FakeXhr.sent).toHaveLength(0);
});
