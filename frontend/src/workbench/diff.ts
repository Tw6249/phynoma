/** 行级 Myers 差异，输出统一视图与双栏并排（Split）视图，支持忽略空白与上下文折叠 */

export type DiffLine =
  | { kind: "ctx" | "add" | "del"; text: string; oldNo: number | null; newNo: number | null }
  | { kind: "gap"; hidden: number };

export type SplitDiffRow =
  | { kind: "gap"; hidden: number }
  | {
      kind: "row";
      left: { kind: "ctx" | "del" | "empty"; no: number | null; text: string };
      right: { kind: "ctx" | "add" | "empty"; no: number | null; text: string };
    };

type Op = { kind: "ctx" | "add" | "del"; oldIdx?: number; newIdx?: number };

function myers(aKey: string[], bKey: string[]): Op[] {
  const n = aKey.length;
  const m = bKey.length;
  const max = n + m;
  const off = max;
  const v = new Int32Array(2 * max + 2);
  const trace: Int32Array[] = [];
  outer: for (let d = 0; d <= max; d++) {
    trace.push(v.slice());
    for (let k = -d; k <= d; k += 2) {
      let x = k === -d || (k !== d && v[off + k - 1] < v[off + k + 1]) ? v[off + k + 1] : v[off + k - 1] + 1;
      let y = x - k;
      while (x < n && y < m && aKey[x] === bKey[y]) {
        x++;
        y++;
      }
      v[off + k] = x;
      if (x >= n && y >= m) break outer;
    }
  }
  const ops: Op[] = [];
  let x = n;
  let y = m;
  for (let d = trace.length - 1; d >= 0; d--) {
    const vv = trace[d];
    const k = x - y;
    const prevK = k === -d || (k !== d && vv[off + k - 1] < vv[off + k + 1]) ? k + 1 : k - 1;
    const prevX = vv[off + prevK];
    const prevY = prevX - prevK;
    while (x > prevX && y > prevY) {
      ops.push({ kind: "ctx", oldIdx: x - 1, newIdx: y - 1 });
      x--;
      y--;
    }
    if (d > 0) {
      if (x === prevX) ops.push({ kind: "add", newIdx: y - 1 });
      else ops.push({ kind: "del", oldIdx: x - 1 });
    }
    x = prevX;
    y = prevY;
  }
  return ops.reverse();
}

function lines(s: string | null | undefined): string[] {
  if (!s) return [];
  const out = s.replace(/\r\n/g, "\n").split("\n");
  if (out.length && out[out.length - 1] === "") out.pop();
  return out;
}

const MAX_CELLS = 4_000_000;

export function unifiedDiff(
  before: string | null | undefined,
  after: string | null | undefined,
  context = 3,
  ignoreWhitespace = false,
): DiffLine[] {
  const a = lines(before);
  const b = lines(after);
  const norm = (s: string) => (ignoreWhitespace ? s.trim().replace(/\s+/g, " ") : s);
  const aKey = ignoreWhitespace ? a.map(norm) : a;
  const bKey = ignoreWhitespace ? b.map(norm) : b;

  let ops: Op[];
  if ((a.length + 1) * (b.length + 1) > MAX_CELLS && a.length > 2000 && b.length > 2000) {
    ops = [
      ...a.map((_, oldIdx) => ({ kind: "del" as const, oldIdx })),
      ...b.map((_, newIdx) => ({ kind: "add" as const, newIdx })),
    ];
  } else {
    ops = myers(aKey, bKey);
  }
  const full: DiffLine[] = [];
  for (const op of ops) {
    if (op.kind === "ctx") {
      full.push({ kind: "ctx", text: b[op.newIdx!], oldNo: op.oldIdx! + 1, newNo: op.newIdx! + 1 });
    } else if (op.kind === "del") {
      full.push({ kind: "del", text: a[op.oldIdx!], oldNo: op.oldIdx! + 1, newNo: null });
    } else {
      full.push({ kind: "add", text: b[op.newIdx!], oldNo: null, newNo: op.newIdx! + 1 });
    }
  }
  const keep = new Array(full.length).fill(false);
  full.forEach((l, i) => {
    if (l.kind !== "ctx") {
      for (let j = Math.max(0, i - context); j <= Math.min(full.length - 1, i + context); j++) keep[j] = true;
    }
  });
  const out: DiffLine[] = [];
  let hidden = 0;
  full.forEach((l, i) => {
    if (keep[i]) {
      if (hidden) out.push({ kind: "gap", hidden });
      hidden = 0;
      out.push(l);
    } else hidden++;
  });
  if (hidden) out.push({ kind: "gap", hidden });
  return out;
}

export function toSplitRows(diffLines: DiffLine[]): SplitDiffRow[] {
  const rows: SplitDiffRow[] = [];
  let i = 0;
  while (i < diffLines.length) {
    const cur = diffLines[i];
    if (cur.kind === "gap") {
      rows.push({ kind: "gap", hidden: cur.hidden });
      i++;
      continue;
    }
    if (cur.kind === "ctx") {
      rows.push({
        kind: "row",
        left: { kind: "ctx", no: cur.oldNo, text: cur.text },
        right: { kind: "ctx", no: cur.newNo, text: cur.text },
      });
      i++;
      continue;
    }
    type CodeDiffLine = Exclude<DiffLine, { kind: "gap" }>;
    const dels: CodeDiffLine[] = [];
    const adds: CodeDiffLine[] = [];
    while (i < diffLines.length && diffLines[i].kind === "del") {
      dels.push(diffLines[i] as CodeDiffLine);
      i++;
    }
    while (i < diffLines.length && diffLines[i].kind === "add") {
      adds.push(diffLines[i] as CodeDiffLine);
      i++;
    }
    const n = Math.max(dels.length, adds.length);
    for (let k = 0; k < n; k++) {
      const d = dels[k];
      const a = adds[k];
      rows.push({
        kind: "row",
        left: d ? { kind: "del", no: d.oldNo ?? null, text: d.text } : { kind: "empty", no: null, text: "" },
        right: a ? { kind: "add", no: a.newNo ?? null, text: a.text } : { kind: "empty", no: null, text: "" },
      });
    }
  }
  return rows;
}

export function countChanges(d: DiffLine[]): { additions: number; deletions: number } {
  let additions = 0;
  let deletions = 0;
  for (const l of d) {
    if (l.kind === "add") additions++;
    else if (l.kind === "del") deletions++;
  }
  return { additions, deletions };
}
