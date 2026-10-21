/** Keep the Blob URL alive while mobile/desktop browsers begin the download. */
export function downloadClaimBlob(blob: Blob, filename: string): () => void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.style.display = "none";
  let released = false;
  const release = () => { if (!released) { released = true; clearTimeout(timer); URL.revokeObjectURL(url); } };
  const timer = setTimeout(release, 60_000);
  try { document.body.append(link); link.click(); }
  catch (caught) { release(); throw caught; }
  finally { link.remove(); }
  return release;
}
