/** Every image reserves its space before it loads (D462, D495): `width` and `height` on each
 * `<img>`, so the browser knows the shape even before the CSS or the file arrives. */
import { describe, expect, it } from "vitest";

const sources = import.meta.glob<string>(["/src/**/*.tsx", "!/src/**/*.test.tsx"], {
  query: "?raw",
  import: "default",
  eager: true,
});

/** Each `<img …>` element's attribute text (up to its closing `/>` or `>`). */
function imgTags(source: string): string[] {
  return [...source.matchAll(/<img\b([\s\S]*?)\/?>/g)].map((m) => m[1] ?? "");
}

describe("images", () => {
  it("finds the app's images (the scan isn't empty)", () => {
    const count = Object.values(sources).reduce((n, s) => n + imgTags(s).length, 0);
    expect(count).toBeGreaterThanOrEqual(6);
  });

  it.each(Object.entries(sources).filter(([, s]) => imgTags(s).length > 0))(
    "%s gives every <img> a width and a height",
    (_path, source) => {
      for (const attrs of imgTags(source)) {
        expect(attrs).toMatch(/\bwidth=/);
        expect(attrs).toMatch(/\bheight=/);
      }
    },
  );
});
