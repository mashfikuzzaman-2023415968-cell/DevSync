/** A code editor. The editor itself is its own chunk, loaded when a coding screen opens (D326). */
import { lazy, Suspense } from "react";
import { Skeleton } from "@/components/ui/Display";
import type { EditorProps } from "./EditorCore";

const EditorCore = lazy(() => import("./EditorCore"));

export function CodeEditor(props: EditorProps) {
  return (
    <Suspense fallback={<Skeleton className="h-full min-h-64 rounded-none" />}>
      <EditorCore {...props} />
    </Suspense>
  );
}
