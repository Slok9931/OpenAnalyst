import { useAuthStore } from '../store/authStore';
import { refreshOnce } from './authFetch';
import { api, type Schemas } from './client';
import { API_URL } from './config';
import { toApiError } from './errors';

type Progress = (percent: number) => void;

// fetch cannot report upload progress, so this one request uses XMLHttpRequest.
function send(file: File, token: string | undefined, onProgress: Progress) {
  return new Promise<{ status: number; text: string }>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', `${API_URL}/api/v1/datasets`);
    if (token) xhr.setRequestHeader('Authorization', `Bearer ${token}`);
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress(Math.round((event.loaded / event.total) * 100));
    };
    xhr.onload = () => resolve({ status: xhr.status, text: xhr.responseText });
    xhr.onerror = () => reject(new TypeError('Network error'));
    const form = new FormData();
    form.append('file', file);
    xhr.send(form);
  });
}

export async function uploadDataset(file: File, onProgress: Progress = () => undefined) {
  // Refresh an expired token now, not after the whole file has been sent.
  await api.GET('/api/v1/auth/me');
  const token = useAuthStore.getState().tokens?.accessToken;
  let result = await send(file, token, onProgress);
  if (result.status === 401 && token) {
    await refreshOnce(token);
    const newToken = useAuthStore.getState().tokens?.accessToken;
    if (newToken) result = await send(file, newToken, onProgress);
  }
  if (result.status !== 201) {
    throw await toApiError(new Response(result.text, { status: result.status }));
  }
  return JSON.parse(result.text) as Schemas['DatasetUploadResponse'];
}
