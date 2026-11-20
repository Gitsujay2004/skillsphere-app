import Button from "../ui/Button.jsx";
import { useNotesDownload } from "../hooks/useNotesDownload.js";

export default function NotesDownloadButton({
  liveSessionId,
  skill,
  enabled = true,
  variant = "secondary",
  size = "sm",
  className = "",
  showMessage = true,
}) {
  const {
    buttonState,
    retrying,
    cancelling,
    errorMessage,
    download,
    retry,
    cancel,
  } = useNotesDownload(liveSessionId, { enabled, skill });

  const message = buttonState.message || errorMessage;

  return (
    <div className="space-y-1">
      <Button
        variant={variant}
        size={size}
        className={className}
        loading={buttonState.showSpinner}
        disabled={buttonState.disabled}
        aria-disabled={buttonState.disabled}
        onClick={download}
        title={message || buttonState.label}
      >
        {buttonState.label}
      </Button>
      {buttonState.showRetry && (
        <Button
          variant="danger"
          size="sm"
          className="w-full"
          loading={retrying}
          onClick={retry}
        >
          Retry Notes
        </Button>
      )}
      {buttonState.showCancel && (
        <Button
          variant="outline"
          size="sm"
          className="w-full text-stone-600 dark:text-stone-300"
          loading={cancelling}
          onClick={cancel}
        >
          Cancel Generation
        </Button>
      )}
      {showMessage && message && (
        <p
          aria-live="polite"
          className={`text-xs ${
            buttonState.state === "failed" || (errorMessage && !buttonState.message)
              ? "text-rose-600 dark:text-rose-400"
              : "text-slate-500 dark:text-slate-400"
          }`}
        >
          {message}
        </p>
      )}
    </div>
  );
}
