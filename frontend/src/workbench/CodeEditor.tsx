/** CodeMirror 6 编辑器（整个组件通过 React.lazy 按需加载，不进主包） */
import { useEffect, useRef } from "react";
import { Compartment, EditorState } from "@codemirror/state";
import {
  crosshairCursor, drawSelection, EditorView, highlightActiveLine, highlightActiveLineGutter,
  highlightSpecialChars, keymap, lineNumbers, rectangularSelection,
} from "@codemirror/view";
import { defaultKeymap, history, historyKeymap, indentWithTab } from "@codemirror/commands";
import {
  bracketMatching, defaultHighlightStyle, foldGutter, foldKeymap, indentOnInput, syntaxHighlighting,
} from "@codemirror/language";
import { highlightSelectionMatches, searchKeymap } from "@codemirror/search";
import { closeBrackets, closeBracketsKeymap } from "@codemirror/autocomplete";
import { oneDark } from "@codemirror/theme-one-dark";
import { isDark as dark, onThemeChange } from "../lib/theme";
import { languageOf, loadLanguage } from "./languages";

const baseTheme = EditorView.theme({
  "&": { height: "100%", fontSize: "12.5px", backgroundColor: "transparent" },
  ".cm-scroller": { fontFamily: "var(--font-mono)", lineHeight: "1.6" },
  ".cm-gutters": { backgroundColor: "transparent", borderRight: "1px solid rgb(var(--line))", color: "rgb(var(--subtle))" },
  ".cm-activeLineGutter": { backgroundColor: "transparent", color: "rgb(var(--fg))" },
  "&.cm-focused": { outline: "none" },
});

const lightTheme = EditorView.theme({
  ".cm-activeLine": { backgroundColor: "rgb(var(--hover) / 0.5)" },
}, { dark: false });

interface Props {
  path: string;
  value: string;
  language?: string | null;
  readOnly?: boolean;
  onChange?: (v: string) => void;
  onSave?: () => void;
}

export default function CodeEditor({ path, value, language, readOnly, onChange, onSave }: Props) {
  const host = useRef<HTMLDivElement>(null);
  const view = useRef<EditorView | null>(null);
  const langC = useRef(new Compartment());
  const themeC = useRef(new Compartment());
  const roC = useRef(new Compartment());
  const cb = useRef({ onChange, onSave });
  cb.current = { onChange, onSave };

  // 文件切换时重建编辑器
  useEffect(() => {
    if (!host.current) return;
    const v = new EditorView({
      parent: host.current,
      state: EditorState.create({
        doc: value,
        extensions: [
          lineNumbers(), highlightActiveLineGutter(), highlightSpecialChars(), history(), foldGutter(),
          drawSelection(), EditorState.allowMultipleSelections.of(true), indentOnInput(),
          bracketMatching(), closeBrackets(), rectangularSelection(), crosshairCursor(), highlightActiveLine(),
          highlightSelectionMatches(),
          keymap.of([
            { key: "Mod-s", preventDefault: true, run: () => { cb.current.onSave?.(); return true; } },
            ...closeBracketsKeymap, ...defaultKeymap, ...searchKeymap, ...historyKeymap, ...foldKeymap, indentWithTab,
          ]),
          baseTheme,
          themeC.current.of(dark() ? oneDark : [lightTheme, syntaxHighlighting(defaultHighlightStyle, { fallback: true })]),
          langC.current.of([]),
          roC.current.of(EditorState.readOnly.of(!!readOnly)),
          EditorView.updateListener.of((u) => {
            if (u.docChanged) cb.current.onChange?.(u.state.doc.toString());
          }),
        ],
      }),
    });
    view.current = v;
    let alive = true;
    void loadLanguage(languageOf(path, language)).then((ext) => {
      if (alive && ext) v.dispatch({ effects: langC.current.reconfigure(ext) });
    });
    const off = onThemeChange(() =>
      v.dispatch({
        effects: themeC.current.reconfigure(
          dark() ? oneDark : [lightTheme, syntaxHighlighting(defaultHighlightStyle, { fallback: true })],
        ),
      }),
    );
    return () => {
      alive = false;
      off();
      v.destroy();
      view.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path]);

  // 外部内容变化（重新加载 / 智能体修改）且与编辑器不同步时替换文档
  useEffect(() => {
    const v = view.current;
    if (!v) return;
    const cur = v.state.doc.toString();
    if (cur !== value) v.dispatch({ changes: { from: 0, to: cur.length, insert: value } });
  }, [value]);

  useEffect(() => {
    view.current?.dispatch({ effects: roC.current.reconfigure(EditorState.readOnly.of(!!readOnly)) });
  }, [readOnly]);

  return <div ref={host} className="h-full min-h-0 overflow-hidden" />;
}
