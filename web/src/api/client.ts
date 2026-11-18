import { API_BASE, MOCK } from "@/lib/config";
import { mockGet } from "./mock";

export class ApiError extends Error {
    constructor(message: string, readonly status: number) {
        super(message);
        this.name = "ApiError";
    }
}

/** GET a JSON endpoint. With VITE_MOCK=true it serves sample data and never touches the network. */
export async function getJson<T>(path: string): Promise<T> {
    if (MOCK) {
        await new Promise((r) => setTimeout(r, 120)); // feel like a real request
        return mockGet(path) as T;
    }
    let res: Response;
    try {
        res = await fetch(`${API_BASE}${path}`, { credentials: "same-origin" });
    } catch {
        throw new ApiError("Can't reach the server. Is the API running (and the SSH tunnel open)?", 0);
    }
    if (!res.ok) {
        let message = `Request failed (${res.status})`;
        try {
            const body = (await res.json()) as { error?: { message?: string } };
            if (body.error?.message) message = body.error.message;
        } catch { /* body was not JSON */ }
        throw new ApiError(message, res.status);
    }
    return (await res.json()) as T;
}