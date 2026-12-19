// Token kept in memory and mirrored to sessionStorage so a reload keeps the session (A7-3).
export type Audience = "tenant" | "platform";
export type Session = { token: string; aud: Audience };

const KEY = "mint.session";
let current: Session | null = (() => {
  try {
    const raw = sessionStorage.getItem(KEY);
    return raw ? (JSON.parse(raw) as Session) : null;
  } catch {
    return null;
  }
})();
const listeners = new Set<() => void>();

export const auth = {
  get: () => current,
  set(s: Session) {
    current = s;
    sessionStorage.setItem(KEY, JSON.stringify(s));
    listeners.forEach((l) => l());
  },
  clear() {
    const aud = current?.aud;
    current = null;
    sessionStorage.removeItem(KEY);
    if (aud) sessionStorage.setItem("mint.lastAud", aud);
    listeners.forEach((l) => l());
  },
  subscribe(l: () => void) {
    listeners.add(l);
    return () => listeners.delete(l);
  },
  loginPathFor() {
    return sessionStorage.getItem("mint.lastAud") === "platform" ? "/platform/login" : "/login";
  },
};
