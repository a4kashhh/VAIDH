export interface DiffToken {
  type: "equal" | "insert" | "delete";
  text: string;
}

/**
 * Computes a clean word-by-word LCS diff between two strings
 * for legal redlining (insertions in green, deletions in red strikethrough).
 */
export function computeWordDiff(oldText: string, newText: string): DiffToken[] {
  const a = oldText.split(/(\s+)/).filter((t) => t.length > 0);
  const b = newText.split(/(\s+)/).filter((t) => t.length > 0);
  const m = a.length;
  const n = b.length;

  // Fallback for very large blocks
  if (m * n > 40000) {
    const out: DiffToken[] = [];
    if (oldText) out.push({ type: "delete", text: oldText });
    if (newText) out.push({ type: "insert", text: newText });
    return out;
  }

  const dp: number[][] = Array.from({ length: m + 1 }, () => new Array(n + 1).fill(0));
  for (let i = m - 1; i >= 0; i--) {
    for (let j = n - 1; j >= 0; j--) {
      if (a[i] === b[j]) {
        dp[i][j] = 1 + dp[i + 1][j + 1];
      } else {
        dp[i][j] = Math.max(dp[i + 1][j], dp[i][j + 1]);
      }
    }
  }

  const raw: DiffToken[] = [];
  let i = 0;
  let j = 0;
  while (i < m && j < n) {
    if (a[i] === b[j]) {
      raw.push({ type: "equal", text: a[i] });
      i++;
      j++;
    } else if (dp[i + 1][j] >= dp[i][j + 1]) {
      raw.push({ type: "delete", text: a[i] });
      i++;
    } else {
      raw.push({ type: "insert", text: b[j] });
      j++;
    }
  }
  while (i < m) {
    raw.push({ type: "delete", text: a[i++] });
  }
  while (j < n) {
    raw.push({ type: "insert", text: b[j++] });
  }

  // Coalesce adjacent tokens of the same type
  const merged: DiffToken[] = [];
  for (const tok of raw) {
    const last = merged[merged.length - 1];
    if (last && last.type === tok.type) {
      last.text += tok.text;
    } else {
      merged.push({ ...tok });
    }
  }
  return merged;
}
