// Raccoglie TipTap in un solo file, usato da processi/static/processi/editor/documenti.js.
// Per rigenerarlo: npm install && npm run crea
export { Editor, Extension, Node, mergeAttributes } from "@tiptap/core";
export { default as StarterKit } from "@tiptap/starter-kit";
export { ListItem } from "@tiptap/extension-list";
export { TableCell, TableHeader, TableKit } from "@tiptap/extension-table";
export { default as TextAlign } from "@tiptap/extension-text-align";
