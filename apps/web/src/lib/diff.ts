export interface DiffLine {
  kind: "add" | "remove" | "context" | "note";
  text: string;
  before: number | null;
  after: number | null;
}

export interface DiffHunk {
  header: string;
  lines: DiffLine[];
}

export interface DiffFile {
  path: string;
  hunks: DiffHunk[];
  added: number;
  removed: number;
}

const strip = (name: string) => name.replace(/^[ab]\//, "").replace(/\t.*$/, "");

export function parseDiff(text: string): DiffFile[] {
  const files: DiffFile[] = [];
  let file: DiffFile | null = null;
  let hunk: DiffHunk | null = null;
  let left = 0;
  let right = 0;
  let leftRemaining = 0;
  let rightRemaining = 0;
  let source = "";

  const begin = (path: string) => {
    file = { path, hunks: [], added: 0, removed: 0 };
    hunk = null;
    files.push(file);
  };

  const rows = text.split("\n");
  if (rows.at(-1) === "") rows.pop();
  for (const row of rows) {
    const line = row.endsWith("\r") ? row.slice(0, -1) : row;
    const inHunk = hunk !== null && (leftRemaining > 0 || rightRemaining > 0);
    if (!inHunk) {
      const git = /^diff --git a\/(.+) b\/(.+)$/.exec(line);
      if (git) {
        begin(git[2] ?? "");
        continue;
      }
      if (line.startsWith("--- ")) {
        source = strip(line.slice(4));
        continue;
      }
      if (line.startsWith("+++ ")) {
        const target = strip(line.slice(4));
        const path = target === "/dev/null" ? source : target;
        const current = file as DiffFile | null;
        if (!current || current.hunks.length > 0) begin(path);
        else current.path = path;
        continue;
      }
    }
    const header = /^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$/.exec(line);
    const current = file as DiffFile | null;
    if (!inHunk && header && current) {
      left = Number(header[1]);
      leftRemaining = Number(header[2] ?? 1);
      right = Number(header[3]);
      rightRemaining = Number(header[4] ?? 1);
      hunk = { header: line, lines: [] };
      current.hunks.push(hunk);
      continue;
    }
    if (!hunk || !current) continue;
    const lines = (hunk as DiffHunk).lines;
    if (line.startsWith("\\")) {
      lines.push({ kind: "note", text: line.slice(2), before: null, after: null });
    } else if (!inHunk) {
      continue;
    } else if (line.startsWith("+")) {
      lines.push({ kind: "add", text: line.slice(1), before: null, after: right++ });
      rightRemaining -= 1;
      current.added += 1;
    } else if (line.startsWith("-")) {
      lines.push({ kind: "remove", text: line.slice(1), before: left++, after: null });
      leftRemaining -= 1;
      current.removed += 1;
    } else {
      lines.push({ kind: "context", text: line.slice(1), before: left++, after: right++ });
      leftRemaining -= 1;
      rightRemaining -= 1;
    }
  }
  return files;
}
