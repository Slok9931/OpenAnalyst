"use client";
import { useQueryClient } from "@tanstack/react-query";
import { CloudUpload, Lightbulb } from "lucide-react";
import { useEffect, useState } from "react";

import { Button, buttonVariants } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { cn } from "@/lib/utils";
import { Link } from "@/src/router";

import {
  ACCEPTED,
  SUPPORTED_FILE_TYPES,
  type Upload,
  useUploadStore,
} from "../store/uploadStore";
import { PLAN_PATH } from "./UpgradeNotice";

function statusText({ status, progress, error }: Upload): string {
  if (status === "error") return error ?? "Upload failed";
  if (status === "done") return "Uploaded";
  if (status === "queued") return "Waiting…";
  return progress < 100 ? `Uploading ${progress}%` : "Processing…";
}

export function UploadDropzone() {
  const queryClient = useQueryClient();
  const { uploads, addFiles, dismiss } = useUploadStore();
  const [dragging, setDragging] = useState(false);

  // Stop the browser from opening a file dropped just outside the box.
  useEffect(() => {
    const prevent = (event: Event) => event.preventDefault();
    window.addEventListener("dragover", prevent);
    window.addEventListener("drop", prevent);
    return () => {
      window.removeEventListener("dragover", prevent);
      window.removeEventListener("drop", prevent);
    };
  }, []);

  const add = (files: FileList | null) =>
    addFiles(Array.from(files ?? []), queryClient);

  return (
    <div className="space-y-2">
      <label
        className={cn(
          "focus-within:ring-ring/50 hover:border-primary bg-card flex cursor-pointer flex-wrap items-center gap-4 rounded-xl border-2 border-dashed p-4 transition-colors focus-within:ring-[3px]",
          dragging && "border-primary bg-accent",
        )}
        onDragOver={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget as Node))
            setDragging(false);
        }}
        onDrop={(event) => {
          event.preventDefault();
          setDragging(false);
          add(event.dataTransfer.files);
        }}
      >
        <span className="bg-primary text-primary-foreground grid size-11 shrink-0 place-items-center rounded-lg">
          <CloudUpload className="size-5" />
        </span>
        <span className="min-w-0 flex-1">
          <span className="block font-semibold">
            {dragging ? "Drop to upload" : "Drop files here or click to choose"}
          </span>
          <span className="text-muted-foreground block text-sm">
            {SUPPORTED_FILE_TYPES}
          </span>
        </span>
        <input
          type="file"
          multiple
          accept={ACCEPTED.join(",")}
          aria-label="Upload datasets"
          className="sr-only"
          onChange={(event) => {
            add(event.target.files);
            event.target.value = "";
          }}
        />
      </label>
      <ul className="space-y-2" aria-live="polite">
        {uploads.map((upload) => (
          <li
            key={upload.id}
            className="bg-card space-y-2 rounded-lg border p-3 text-sm"
          >
            <div className="flex items-center gap-2">
              <span className="min-w-0 flex-1 truncate font-medium">
                {upload.name}
              </span>
              <span
                className={
                  upload.status === "error"
                    ? "text-destructive"
                    : "text-muted-foreground"
                }
              >
                {statusText(upload)}
              </span>
              {upload.datasetId && (
                <Link
                  to={`/datasets/${upload.datasetId}?tab=insights`}
                  className={buttonVariants({ size: "sm" })}
                >
                  <Lightbulb /> Show insights
                </Link>
              )}
              {upload.upgrade && (
                <Link to={PLAN_PATH} className={buttonVariants({ size: "sm" })}>
                  See plans
                </Link>
              )}
              {upload.status !== "uploading" && (
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => dismiss(upload.id)}
                >
                  {upload.status === "queued" ? "Cancel" : "Dismiss"}
                </Button>
              )}
            </div>
            {upload.status === "uploading" && (
              <Progress
                aria-label={`Upload progress for ${upload.name}`}
                className={cn(upload.progress === 100 && "animate-pulse")}
                value={upload.progress}
              />
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
