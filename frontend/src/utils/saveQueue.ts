/**
 * Serialize editing saves so blur-debounced field updates never race each other,
 * and so generation/export can wait until every pending edit has been persisted.
 */
let chain: Promise<unknown> = Promise.resolve()

export function enqueueSave<T>(task: () => Promise<T>): Promise<T> {
  const run = () => task()
  const next = chain.then(run, run)
  chain = next.then(
    () => undefined,
    () => undefined,
  )
  return next
}

export function waitForSaves(): Promise<void> {
  return chain.then(
    () => undefined,
    () => undefined,
  )
}
