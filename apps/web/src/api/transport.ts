import type { ComponentType } from "react";
import type { StreamSource } from "./events";

export const send: typeof fetch = (input, init) => fetch(input, init);

export const openSource = (url: string): StreamSource => new EventSource(url) as StreamSource;

export const SampleBanner: ComponentType | null = null;
