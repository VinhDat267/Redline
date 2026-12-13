import { Component } from "react";

/**
 * Top-level error boundary to catch unexpected React render/lifecycle errors
 * and present an accessible recovery UI instead of a blank screen.
 */
export class ErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false, error: null };
  }

  static getDerivedStateFromError(error) {
    return { hasError: true, error };
  }

  componentDidCatch(error, errorInfo) {
    console.error("Unhandled application error:", error, errorInfo);
    this.props.onError?.(error, errorInfo);
  }

  handleReload = () => {
    if (typeof this.props.onReload === "function") {
      this.props.onReload();
      return;
    }
    window.location.reload();
  };

  render() {
    if (this.state.hasError) {
      return (
        <main
          role="alert"
          aria-live="assertive"
          className="min-h-screen flex items-center justify-center bg-white px-6 py-12"
        >
          <div className="max-w-md w-full rounded-lg border border-[#E6E8EA] bg-white p-8 text-center shadow-sm">
            <div
              className="mx-auto mb-4 w-12 h-12 bg-[#F0B90B] flex items-center justify-center text-[#1E2026] font-bold text-xl"
              style={{ borderRadius: "6px" }}
              aria-hidden="true"
            >
              !
            </div>
            <h1 className="text-[22px] font-semibold text-[#1E2026] mb-2">
              Something went wrong
            </h1>
            <p className="text-[14px] text-[#848E9C] mb-6 leading-relaxed">
              An unexpected error interrupted this page. Reload the application to recover your workspace.
            </p>
            <button
              type="button"
              onClick={this.handleReload}
              className="inline-flex items-center justify-center rounded-md bg-[#F0B90B] hover:bg-[#FFD000] text-[#1E2026] font-medium text-[14px] px-5 py-2.5 transition-colors cursor-pointer"
            >
              Reload page
            </button>
          </div>
        </main>
      );
    }

    return this.props.children;
  }
}
