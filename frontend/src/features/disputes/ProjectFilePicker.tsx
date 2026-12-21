/** Files already in the project, to attach to a case (up to ten, D266). */
import { Checkbox } from "@/components/ui/Choice";
import { useProjectFiles } from "@/features/workspace/filesApi";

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
  const files = useProjectFiles(projectId);
  const list = files.data?.pages.flatMap((p) => p.items) ?? [];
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
