import type { QueryClient } from "@tanstack/react-query";
import { create } from "zustand";

import { errorMessage, needsUpgrade } from "../api/errors";
import { uploadDataset } from "../api/upload";

export const ACCEPTED = [".csv", ".tsv", ".xlsx", ".xls", ".json", ".parquet"];
export const SUPPORTED_FILE_TYPES = "CSV, TSV, Excel, JSON or Parquet";

export interface Upload {
  id: string;
  name: string;
  status: "queued" | "uploading" | "done" | "error";
  progress: number;
  error?: string;
  datasetId?: string;
  upgrade?: boolean;
}

interface UploadState {
  uploads: Upload[];
  addFiles: (files: File[], queryClient: QueryClient) => void;
  dismiss: (id: string) => void;
}

// One upload at a time, because the server converts each file as it arrives.
let queue: Promise<void> = Promise.resolve();

// A store, not component state, so uploads stay visible after leaving the page.
export const useUploadStore = create<UploadState>()((set, get) => {
  const update = (id: string, changes: Partial<Upload>) =>
    set(({ uploads }) => ({
      uploads: uploads.map((item) =>
        item.id === id ? { ...item, ...changes } : item,
      ),
    }));

  async function run(id: string, file: File, queryClient: QueryClient) {
    // Gone if dismissed or signed out while waiting.
    if (!get().uploads.some((item) => item.id === id)) return;
    update(id, { status: "uploading" });
    try {
      const dataset = await uploadDataset(file, (progress) =>
        update(id, { progress }),
      );
      update(id, { status: "done", datasetId: dataset.id });
      await queryClient.invalidateQueries({ queryKey: ["datasets"] });
    } catch (error) {
      update(id, {
        status: "error",
        error: errorMessage(error),
        upgrade: needsUpgrade(error),
      });
    }
  }

  return {
    uploads: [],
    addFiles: (files, queryClient) => {
      for (const file of files) {
        const id = crypto.randomUUID();
        const accepted = ACCEPTED.some((ext) =>
          file.name.toLowerCase().endsWith(ext),
        );
        const upload: Upload = accepted
          ? { id, name: file.name, status: "queued", progress: 0 }
          : {
              id,
              name: file.name,
              status: "error",
              progress: 0,
              error: `This file type isn't supported. Use ${SUPPORTED_FILE_TYPES}.`,
            };
        set(({ uploads }) => ({ uploads: [...uploads, upload] }));
        if (accepted) queue = queue.then(() => run(id, file, queryClient));
      }
    },
    dismiss: (id) =>
      set(({ uploads }) => ({ uploads: uploads.filter((u) => u.id !== id) })),
  };
});
