import { send as defaultSend } from "#transport";
import type { Challenge, ChallengeCreate, BoutRequest, TitleView } from "./types";
import type {
  Capabilities,
  ComparisonView,
  ConnectorEvidence,
  DemoReport,
  ErrorBody,
  ExperimentView,
  FailureMatch,
  FailureRecord,
  IssueRef,
  PlanDigest,
  PlanRequest,
  Project,
  ProjectCreate,
  SessionView,
} from "./types";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }

  get offline(): boolean {
    return this.code === "offline";
  }
}

export function toApiError(error: unknown): ApiError {
  if (error instanceof ApiError) return error;
  return new ApiError(0, "unexpected", "Something went wrong in this page.");
}

const isErrorBody = (value: unknown): value is ErrorBody =>
  typeof value === "object" && value !== null && "code" in value && "message" in value;

export function createClient(send: typeof fetch = defaultSend, base = "") {
  async function request(path: string, init: RequestInit = {}): Promise<Response> {
    const headers = new Headers(init.headers);
    const method = init.method ?? "GET";
    if (method !== "GET") headers.set("x-lastfix-request", "1");
    if (init.body !== undefined) headers.set("content-type", "application/json");
    let response: Response;
    try {
      response = await send(base + path, { ...init, method, headers, credentials: "same-origin" });
    } catch (error) {
      if (error instanceof DOMException && error.name === "AbortError") throw error;
      throw new ApiError(0, "offline", "The Last Fix Standing server did not answer.");
    }
    if (response.ok) return response;
    const body: unknown = await response.json().catch(() => null);
    if (isErrorBody(body)) throw new ApiError(response.status, body.code, body.message);
    throw new ApiError(response.status, "http", `The server answered with ${response.status}.`);
  }

  const get = async <T>(path: string, signal?: AbortSignal): Promise<T> =>
    (await (await request(path, { signal })).json()) as T;

  const post = async <T>(path: string, body?: unknown): Promise<T> =>
    (await (
      await request(path, {
        method: "POST",
        body: body === undefined ? undefined : JSON.stringify(body),
      })
    ).json()) as T;

  const experiment = (id: string) => `/api/experiments/${encodeURIComponent(id)}`;
  const challenge = (id: string) => `/api/challenges/${encodeURIComponent(id)}`;

  return {
    capabilities: (signal?: AbortSignal) => get<Capabilities>("/api/capabilities", signal),
    demo: (signal?: AbortSignal) => get<DemoReport>("/api/demo/latest", signal),
    session: (signal?: AbortSignal) => get<SessionView>("/api/session", signal),
    signIn: (passphrase: string) => post<SessionView>("/api/session", { passphrase }),
    signOut: async () =>
      (await (await request("/api/session", { method: "DELETE" })).json()) as SessionView,
    projects: (signal?: AbortSignal) => get<Project[]>("/api/projects", signal),
    createProject: (body: ProjectCreate) => post<Project>("/api/projects", body),
    importIssue: (projectId: string, issueNumber: number) =>
      post<IssueRef>(`/api/projects/${encodeURIComponent(projectId)}/issue-import`, {
        issue_number: issueNumber,
      }),
    plan: (body: PlanRequest) => post<ExperimentView>("/api/experiments/plan", body),
    experiments: (signal?: AbortSignal) => get<ExperimentView[]>("/api/experiments", signal),
    experiment: (id: string, signal?: AbortSignal) => get<ExperimentView>(experiment(id), signal),
    digest: (id: string, signal?: AbortSignal) =>
      get<PlanDigest>(`${experiment(id)}/digest`, signal),
    approve: (id: string, sha: string) =>
      post<ExperimentView>(`${experiment(id)}/approve`, { spec_sha256: sha }),
    run: (id: string, key: string) =>
      post<ExperimentView>(`${experiment(id)}/run`, { idempotency_key: key }),
    cancel: (id: string) => post<ExperimentView>(`${experiment(id)}/cancel`),
    comparison: (id: string, signal?: AbortSignal) =>
      get<ComparisonView>(`${experiment(id)}/comparison`, signal),
    export: (id: string) => post<ConnectorEvidence[]>(`${experiment(id)}/export`),
    artifact: async (id: string, artifactId: string, signal?: AbortSignal) =>
      request(artifactPath(id, artifactId), { signal }).then((r) => r.blob()),
    memory: (projectId: string, signal?: AbortSignal) =>
      get<FailureRecord[]>(`/api/memory?${new URLSearchParams({ project_id: projectId })}`, signal),
    searchMemory: (projectId: string, q: string, signal?: AbortSignal) =>
      get<FailureMatch[]>(
        `/api/memory/search?${new URLSearchParams({ project_id: projectId, q })}`,
        signal,
      ),
    title: (signal?: AbortSignal) => get<TitleView>("/api/title", signal),
    liveTitle: (signal?: AbortSignal) => get<TitleView>("/api/title/live", signal),
    challenge: (body: ChallengeCreate) => post<Challenge>("/api/challenges", body),
    challenges: (signal?: AbortSignal) => get<Challenge[]>("/api/challenges", signal),
    declineChallenge: (id: string) => post<Challenge>(`${challenge(id)}/decline`),
    planFight: (id: string, body: BoutRequest) =>
      post<ExperimentView>(`${challenge(id)}/plan`, body),
  };
}

export const artifactPath = (id: string, artifactId: string) =>
  `/api/experiments/${encodeURIComponent(id)}/artifacts/${encodeURIComponent(artifactId)}`;

export const api = createClient();
