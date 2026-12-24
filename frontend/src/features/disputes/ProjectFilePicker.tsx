/** Files already in the project, to attach to a case (up to ten, D266). A suspended person can't
 * open the workspace, so they add a file for the case right here (§25.7.4). */
import { useState } from "react";
import { Checkbox } from "@/components/ui/Choice";
import { FileDropzone } from "@/components/ui/FileDropzone";
import { useMe } from "@/features/auth/api";
import { messageFor } from "@/features/auth/errors";
import {
  PROJECT_FILE_RULE,
  sizeProblem,
  useProjectFiles,
  useUploadFile,
} from "@/features/workspace/filesApi";

export const MAX_FILES = 10;

export function ProjectFilePicker({
  projectId,
  chosen,
  onChange,
}: {
  projectId: string;
  chosen: string[];
  onChange: (ids: string[]) => void;
}) {
  const restricted = useMe().data?.status === "SUSPENDED";
  const files = useProjectFiles(projectId, !restricted);
  const list = files.data?.pages.flatMap((p) => p.items) ?? [];
  if (restricted) return <CaseUpload projectId={projectId} chosen={chosen} onChange={onChange} />;
  if (files.isError || list.length === 0) return null;
  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="mb-1 text-body-sm font-medium text-text">
        Attach project files (up to 10)
      </legend>
      {list.slice(0, 25).map((f) => (
        <Checkbox
          key={f.id}
          label={f.name}
          checked={chosen.includes(f.id)}
          disabled={!chosen.includes(f.id) && chosen.length >= MAX_FILES}
          onCheckedChange={(on) => {
            onChange(on ? [...chosen, f.id] : chosen.filter((x) => x !== f.id));
          }}
        />
      ))}
    </fieldset>
  );
}

function CaseUpload({
  projectId,
  chosen,
  onChange,
}: {
  projectId: string;
  chosen: string[];
  onChange: (ids: string[]) => void;
}) {
  const [progress, setProgress] = useState<number | null>(null);
  const [error, setError] = useState<string | undefined>();
  const [added, setAdded] = useState<{ id: string; name: string }[]>([]);
  const upload = useUploadFile(projectId, setProgress);
  const attached = added.filter((f) => chosen.includes(f.id));
  return (
    <div className="flex flex-col gap-2">
      <FileDropzone
        label="Attach a file (up to 10)"
        rule={PROJECT_FILE_RULE}
        disabled={chosen.length >= MAX_FILES}
        progress={progress}
        error={error}
        resetKey={added.length}
        onFile={(file) => {
          const problem = sizeProblem(file);
          setError(problem ?? undefined);
          if (problem) return;
          setProgress(0);
          upload.mutate(file, {
            onSuccess: (f) => {
              setAdded((a) => [...a, { id: f.id, name: f.name }]);
              onChange([...chosen, f.id]);
            },
            onError: (e) => {
              setError(messageFor(e));
            },
            onSettled: () => {
              setProgress(null);
            },
          });
        }}
      />
      {attached.map((f) => (
        <Checkbox
          key={f.id}
          label={f.name}
          checked
          onCheckedChange={() => {
            onChange(chosen.filter((x) => x !== f.id));
          }}
        />
      ))}
    </div>
  );
}
