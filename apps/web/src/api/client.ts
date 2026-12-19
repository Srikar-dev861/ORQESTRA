import createClient, { type Middleware } from "openapi-fetch";
import type { paths } from "./schema";
import { auth } from "../auth/store";

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string, public details?: unknown) {
    super(message);
  }
}

const authMiddleware: Middleware = {
  onRequest({ request }) {
    const t = auth.get()?.token;
    if (t) request.headers.set("Authorization", `Bearer ${t}`);
    return request;
  },
  onResponse({ response }) {
    if (response.status === 401 && auth.get()) {
      auth.clear();
      window.location.assign(auth.loginPathFor());
    }
    return response;
  },
};

export const api = createClient<paths>({ baseUrl: "" });
api.use(authMiddleware);

type Result<T> = { data?: T; error?: unknown; response: Response };

/** Returns data or throws ApiError built from the backend's {error:{code,message,details}} shape. */
export async function unwrap<T>(p: Promise<Result<T>>): Promise<T> {
  const { data, error, response } = await p;
  if (error !== undefined || !response.ok) {
    const e = (error as { error?: { code?: string; message?: string; details?: unknown } })?.error;
    throw new ApiError(response.status, e?.code ?? "error", e?.message ?? `Request failed (${response.status})`, e?.details);
  }
  return data as T;
}

export function errorMessage(e: unknown): string {
  if (e instanceof ApiError) return e.message;
  if (e instanceof Error) return e.message;
  return "Something went wrong";
}
