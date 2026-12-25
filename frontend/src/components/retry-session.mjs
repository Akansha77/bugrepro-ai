// Holds the submitted request and last completed report across retry attempts.
export function createRetrySession(execute, onChange = () => {}) {
  const state = { input: null, report: null, error: null, running: false };

  function snapshot() {
    return {
      input: state.input ? { ...state.input } : null,
      report: state.report,
      error: state.error,
      running: state.running,
    };
  }

  async function run(input, retry) {
    if (state.running || !input) return null;
    if (!retry) state.input = { repositoryUrl: input.repositoryUrl, bugDescription: input.bugDescription };
    state.running = true;
    state.error = null;
    onChange(snapshot());
    try {
      const report = await execute({ ...state.input }, { retry, previousReport: state.report });
      state.report = report;
      return report;
    } catch (error) {
      state.error = error;
      return null;
    } finally {
      state.running = false;
      onChange(snapshot());
    }
  }

  return {
    submit: (input) => run(input, false),
    retry: () => run(state.input, true),
    getState: snapshot,
  };
}
