/** 行级 Myers 差异，输出带上下文折叠的统一视图 */

export type DiffLine =
  | { kind: "ctx" | "add" | "del"; text: string; oldNo: number | null; newNo: number | null }
  | { kind: "gap"; hidden: number };

type Op = { kind: "ctx" | "add" | "del"; text: string };

function myers(a: string[], b: string[]): Op[] {
  const n = a.length;
  const m = b.length;
  const max = n + m;
  const off = max;
  const v = new Int32Array(2 * max + 2);
  const trace: Int32Array[] = [];
  outer: for (let d = 0; d <= max; d++) {
    trace.push(v.slice());
    for (let k = -d; k <= d; k += 2) {
      let x = k === -d || (k !== d && v[off + k - 1] < v[off + k + 1]) ? v[off + k + 1] : v[off + k - 1] + 1;
      let y = x - k;
      while (x < n && y < m && a[x] === b[y]) {
        x++;
        y++;
      }
      v[off + k] = x;
      if (x >= n && y >= m) break outer;
    }
  }
  // 回溯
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
      ops.push({ kind: "ctx", text: a[x - 1] });
      x--;
      y--;
    }
    if (d > 0) {
      if (x === prevX) ops.push({ kind: "add", text: b[y - 1] });
      else ops.push({ kind: "del", text: a[x - 1] });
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

const MAX_CELLS = 4_000_000; // 两边都很大时退化为整体替换，避免卡死

export function unifiedDiff(before: string | null | undefined, after: string | null | undefined, context = 3): DiffLine[] {
  const a = lines(before);
  const b = lines(after);
  let ops: Op[];
  if ((a.length + 1) * (b.length + 1) > MAX_CELLS && a.length > 2000 && b.length > 2000) {
    ops = [...a.map((t) => ({ kind: "del" as const, text: t })), ...b.map((t) => ({ kind: "add" as const, text: t }))];
  } else {
    ops = myers(a, b);
  }
  const full: DiffLine[] = [];
  let o = 1;
  let nn = 1;
  for (const op of ops) {
    if (op.kind === "ctx") full.push({ kind: "ctx", text: op.text, oldNo: o++, newNo: nn++ });
    else if (op.kind === "del") full.push({ kind: "del", text: op.text, oldNo: o++, newNo: null });
    else full.push({ kind: "add", text: op.text, oldNo: null, newNo: nn++ });
  }
  // 折叠离改动较远的上下文
  const keep = new Array(full.length).fill(false);
  full.forEach((l, i) => {
    if (l.kind !== "ctx") for (let j = Math.max(0, i - context); j <= Math.min(full.length - 1, i + context); j++) keep[j] = true;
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

export function countChanges(d: DiffLine[]): { additions: number; deletions: number } {
  let additions = 0;
  let deletions = 0;
  for (const l of d) {
    if (l.kind === "add") additions++;
    else if (l.kind === "del") deletions++;
  }
  return { additions, deletions };
}
