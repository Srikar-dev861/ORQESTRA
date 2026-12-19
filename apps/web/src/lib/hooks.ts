import { useSyncExternalStore } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, unwrap } from "../api/client";
import { auth } from "../auth/store";

export function useSession() {
  return useSyncExternalStore(auth.subscribe, auth.get);
}

export function useMe() {
  const s = useSession();
  return useQuery({
    queryKey: ["me", s?.token],
    queryFn: () => unwrap(api.GET("/api/me")),
    enabled: s?.aud === "tenant",
    staleTime: 60_000,
  });
}

/** Formats a UTC timestamp in the tenant's timezone (the tenant timezone setting). */
export function useFormatTime() {
  const me = useMe();
  const tz = me.data?.timezone ?? "UTC";
  return (iso?: string | null) => {
    if (!iso) return "—";
    try {
      return new Intl.DateTimeFormat("en-GB", { timeZone: tz, dateStyle: "medium", timeStyle: "medium" }).format(new Date(iso));
    } catch {
      return iso;
    }
  };
}
