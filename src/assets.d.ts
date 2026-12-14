declare module "*.css";

declare module "katex/contrib/auto-render" {
  export interface AutoRenderOptions {
    delimiters?: Array<{ left: string; right: string; display: boolean }>;
    throwOnError?: boolean;
    trust?: boolean;
    ignoredTags?: string[];
    ignoredClasses?: string[];
  }

  export default function renderMathInElement(
    element: HTMLElement,
    options?: AutoRenderOptions
  ): void;
}
