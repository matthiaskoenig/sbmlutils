import {defaultKeymap, history, historyKeymap} from "@codemirror/commands";
import {python, pythonLanguage} from "@codemirror/lang-python";
import {bracketMatching, indentUnit, syntaxHighlighting} from "@codemirror/language";
import {EditorState} from "@codemirror/state";
import {EditorView, keymap, lineNumbers} from "@codemirror/view";
import {autocompletion, completionKeymap} from "@codemirror/autocomplete";
import {parser as xmlParser} from "@lezer/xml";
import {classHighlighter, highlightCode} from "@lezer/highlight";

// Complete the last successful run. Never execute expressions to inspect them.
function suggestions(context, symbols) {
  const match = context.matchBefore(/[\w.]*\[["']\w*|[\w.]+/);
  const token = match?.text || "";
  const start = Math.max(token.lastIndexOf("."), token.lastIndexOf('"'), token.lastIndexOf("'")) + 1;
  if (!token && !context.explicit) return null;
  const path = token.slice(0, start).replace(/\[["']$/, "[]").replace(/\.$/, "");
  const names = symbols[path];
  if (!Array.isArray(names) || !names.length) return null;
  return {
    from: context.pos - token.length + start,
    options: names.map(label => ({label, type: path ? "property" : "variable"})),
    validFor: /^\w*$/,
  };
}

function styled(parent, text, classes) {
  if (!classes) return parent.append(text);
  const span = document.createElement("span");
  span.className = classes;
  span.textContent = text;
  parent.append(span);
}

function highlight(parent, text, parser) {
  highlightCode(text, parser.parse(text), classHighlighter,
    (part, classes) => styled(parent, part, classes), () => parent.append("\n"));
}

// Keep the original file for download. Indent only the display, leaving
// mixed content and text values intact.
function indentXML(text) {
  const parts = [];
  let pos = 0, depth = 0;
  xmlParser.parse(text).iterate({
    enter({name, from, to, node}) {
      if (name !== "Element") return;
      const before = text.slice(pos, from).trimEnd();
      if (before) parts.push(before);
      parts.push("\n", "  ".repeat(depth));
      pos = from;
      const tag = node.getChild("OpenTag");
      if (!tag || !node.getChild("Element") || node.getChildren("Text").some(
        child => text.slice(child.from, child.to).trim()
      )) {
        parts.push(text.slice(from, to));
        pos = to;
        return false;
      }
      depth++;
    },
    leave({name, node}) {
      if (name !== "Element") return;
      depth--;
      const end = node.getChild("CloseTag");
      if (end) {
        parts.push(text.slice(pos, end.from).trimEnd(), "\n", "  ".repeat(depth));
        pos = end.from;
      }
    },
  });
  return (parts.join("") + text.slice(pos)).trimStart();
}

export function showXML(parent, text) {
  const output = document.createDocumentFragment();
  highlight(output, indentXML(text), xmlParser);
  parent.replaceChildren(output);
}

export function showTraceback(parent, message) {
  const output = document.createDocumentFragment();
  for (const line of message.split(/(?<=\n)/)) {
    if (/^\s*File "/.test(line)) highlight(output, line, pythonLanguage.parser);
    else if (/^\s*[~^]+\s*$/.test(line)) styled(output, line, "sp-exception");
    else if (/^    /.test(line)) highlight(output, line, pythonLanguage.parser);
    else if (/^Traceback/.test(line)) styled(output, line, "tok-comment");
    else styled(output, line, "sp-exception");
  }
  parent.replaceChildren(output);
}

export function pythonEditor(parent, edit, run) {
  let symbols = {};
  const extensions = [
    python(), syntaxHighlighting(classHighlighter), bracketMatching(), lineNumbers(),
    autocompletion({defaultKeymap: false}),
    pythonLanguage.data.of({autocomplete: context => suggestions(context, symbols)}),
    history(), indentUnit.of("    "), EditorView.lineWrapping,
    EditorView.contentAttributes.of({
      "aria-label": "Python code",
      autocapitalize: "off", autocorrect: "off", spellcheck: "false",
    }),
    EditorView.updateListener.of(update => {
      if (update.docChanged) edit(update.state.doc.toString());
    }),
    keymap.of([
      {key: "Mod-Enter", run: () => { run(); return true; }},
      ...completionKeymap, ...defaultKeymap, ...historyKeymap,
    ]),
  ];
  const view = new EditorView({parent, extensions});
  return {
    // Switching examples also resets the undo history. Undo must never pull in
    // an unrelated definition or the code of a previous upload.
    load(doc) { symbols = {}; view.setState(EditorState.create({doc, extensions})); },
    complete(next) { symbols = next; },
    text() { return view.state.doc.toString(); },
    destroy() { view.destroy(); },
  };
}
