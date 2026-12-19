/** The editor's languages, each its own chunk (D349), with the completion list: the language's
 * keywords and nothing else (D326). Ids are Judge0's, as `CODING_LANGUAGES` in the backend. */
import type { LanguageSupport } from "@codemirror/language";

const KEYWORDS: Record<number, string> = {
  71: "and as assert async await break class continue def del elif else except False finally for from global if import in is lambda None nonlocal not or pass raise return True try while with yield",
  63: "async await break case catch class const continue debugger default delete do else export extends false finally for from function if import in instanceof let new null of return static super switch this throw true try typeof undefined var void while with yield",
  54: "auto bool break case catch char class const constexpr continue default delete do double else enum explicit extern false float for friend if inline int long namespace new nullptr operator private protected public return short signed sizeof static struct switch template this throw true try typedef typename union unsigned using virtual void while",
};
export const keywordsOf = (languageId: number): string[] =>
  (KEYWORDS[languageId] ?? "").split(" ").filter(Boolean);

export async function loadLanguage(languageId: number): Promise<LanguageSupport | null> {
  if (languageId === 71) return (await import("@codemirror/lang-python")).python();
  if (languageId === 63) return (await import("@codemirror/lang-javascript")).javascript();
  if (languageId === 54) return (await import("@codemirror/lang-cpp")).cpp();
  return null;
}
