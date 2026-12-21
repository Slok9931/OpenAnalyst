import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';

import { ACCEPTED, type Upload, useUploadStore } from '../store/uploadStore';

function statusText({ status, progress, error }: Upload): string {
  if (status === 'error') return error ?? 'Upload failed';
  if (status === 'done') return 'Uploaded';
  if (status === 'queued') return 'Waiting…';
  return progress < 100 ? `Uploading ${progress}%` : 'Processing…';
}

export function UploadDropzone() {
  const queryClient = useQueryClient();
  const { uploads, addFiles, dismiss } = useUploadStore();
  const [dragging, setDragging] = useState(false);

  // Stop the browser from opening a file dropped just outside the box.
  useEffect(() => {
    const prevent = (event: Event) => event.preventDefault();
    window.addEventListener('dragover', prevent);
    window.addEventListener('drop', prevent);
    return () => {
      window.removeEventListener('dragover', prevent);
      window.removeEventListener('drop', prevent);
    };
  }, []);

  const add = (files: FileList | null) => addFiles(Array.from(files ?? []), queryClient);

  return (
    <div className="space-y-2">
      <label
        className={`block cursor-pointer rounded border-2 border-dashed p-6 text-center focus-within:border-slate-900 ${dragging ? 'border-slate-900 bg-slate-100' : 'border-slate-300'}`}
        onDragOver={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget as Node)) setDragging(false);
        }}
        onDrop={(event) => {
          event.preventDefault();
          setDragging(false);
          add(event.dataTransfer.files);
        }}
      >
        Drop files here or click to choose
        <span className="block text-sm text-slate-600">{ACCEPTED.join(', ')}</span>
        <input
          type="file"
          multiple
          accept={ACCEPTED.join(',')}
          aria-label="Upload datasets"
          className="sr-only"
          onChange={(event) => {
            add(event.target.files);
            event.target.value = '';
          }}
        />
      </label>
      <ul className="space-y-2" aria-live="polite">
        {uploads.map((upload) => (
          <li key={upload.id} className="rounded border border-slate-200 p-2 text-sm">
            <span className="font-medium">{upload.name}</span>{' '}
            <span className={upload.status === 'error' ? 'text-red-700' : 'text-slate-600'}>
              {statusText(upload)}
            </span>
            {upload.status === 'uploading' && (
              <progress
                className="block w-full"
                aria-label={`Upload progress for ${upload.name}`}
                max={100}
                value={upload.progress < 100 ? upload.progress : undefined}
              />
            )}
            {upload.status !== 'uploading' && (
              <button type="button" className="ml-2 underline" onClick={() => dismiss(upload.id)}>
                {upload.status === 'queued' ? 'Cancel' : 'Dismiss'}
              </button>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
