import { Configuration, ContextApi, TracesApi, WorldmodelApi } from "@kairosweave/sdk";

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

const config = new Configuration({ basePath: API_BASE });

export const contextApi = new ContextApi(config);
export const tracesApi = new TracesApi(config);
export const worldmodelApi = new WorldmodelApi(config);
