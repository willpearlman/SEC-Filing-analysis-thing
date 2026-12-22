export function Loading({ what }: { what: string }) {
  return (
    <p className="status" role="status">
      Loading {what}&hellip;
    </p>
  );
}

export function ErrorMessage({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <p className="status error" role="alert">
      {message}{" "}
      {onRetry && (
        <button type="button" onClick={onRetry}>
          Retry
        </button>
      )}
    </p>
  );
}
