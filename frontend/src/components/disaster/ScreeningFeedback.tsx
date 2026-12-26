/** Loading, success and error state, pinned to the top of the panel's scroll area. */
export function ScreeningFeedback({ loading, error, notice }: {
  loading: boolean;
  error: string | null;
  notice?: string | null;
}) {
  if (!loading && !error && !notice) return null;
  return (
    <div style={{ position: "sticky", top: 0, zIndex: 1, marginBottom: 6, background: "#fff" }}>
      {error ? (
        <div className="traffic-error" role="alert" style={{ marginTop: 0 }}>{error}</div>
      ) : (
        <div role="status" style={{ padding: "4px 7px", fontSize: 10.5, border: "1px solid #cbd5e1", borderRadius: 3 }}>
          {loading ? "Working…" : notice}
        </div>
      )}
    </div>
  );
}
