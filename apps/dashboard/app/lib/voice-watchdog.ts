/** A slow turn is not a request to pause the session or disconnect its microphone. */
export function armVoiceTurnWatchdog(stage: string, milliseconds: number, isCurrent: () => boolean, report: (message: string) => void) {
  return setTimeout(() => {
    if (isCurrent()) report(`Voice ${stage} is taking longer than expected. You can interrupt, or use Stop voice to reconnect. Your saved conversation is retained.`);
  }, milliseconds);
}
