import {defaultKeymap, history, historyKeymap} from "@codemirror/commands";
import {python} from "@codemirror/lang-python";
import {bracketMatching, indentUnit, syntaxHighlighting} from "@codemirror/language";
import {EditorState} from "@codemirror/state";
import {EditorView, keymap, lineNumbers} from "@codemirror/view";
import {classHighlighter} from "@lezer/highlight";

export function pythonEditor(parent, edit, run) {
  const extensions = [
    python(), syntaxHighlighting(classHighlighter), bracketMatching(), lineNumbers(),
    history(), indentUnit.of("    "), EditorView.lineWrapping,
    EditorView.contentAttributes.of({
      "aria-label": "Python model definition",
      autocapitalize: "off", autocorrect: "off", spellcheck: "false",
    }),
    EditorView.updateListener.of(update => {
      if (update.docChanged) edit(update.state.doc.toString());
    }),
    keymap.of([
      {key: "Mod-Enter", run: () => { run(); return true; }},
      ...defaultKeymap, ...historyKeymap,
    ]),
  ];
  const view = new EditorView({parent, extensions});
  return {
    // Switching examples also resets the undo history. Undo must never pull in
    // an unrelated definition or the code of a previous upload.
    load(doc) { view.setState(EditorState.create({doc, extensions})); },
    text() { return view.state.doc.toString(); },
    destroy() { view.destroy(); },
  };
}
