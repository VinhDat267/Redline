import { diffWords } from "diff";

export function normalizeNfc(value) {
  if (value == null) return "";
  return String(value).normalize("NFC");
}

export function computeWordDiff(oldText, newText) {
  const normalizedOld = normalizeNfc(oldText);
  const normalizedNew = normalizeNfc(newText);
  if (!normalizedOld && !normalizedNew) {
    return [];
  }
  return diffWords(normalizedOld, normalizedNew);
}
