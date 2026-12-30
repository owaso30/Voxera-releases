type RenderFn = () => void | Promise<void>;

let renderImpl: RenderFn = () => {};

export function setRequestRender(fn: RenderFn): void {
  renderImpl = fn;
}

export function requestRender(): void | Promise<void> {
  return renderImpl();
}
