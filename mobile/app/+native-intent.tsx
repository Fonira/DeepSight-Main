/**
 * Native deep links seen by expo-router before it navigates.
 *
 * iOS: after a share, the DeepSight share extension reopens the app with
 * `deepsight://dataUrl=deepsightShareKey#weburl`. That is not a route: left to
 * expo-router it shows the "Unmatched Route" screen under the share flow. The
 * shared content itself is read by <ShareIntentProvider> (expo-share-intent),
 * which listens to the same URL through expo-linking, so here we only keep the
 * router where it is (or on the home screen on a cold start).
 */
import { getShareExtensionKey } from "expo-share-intent";

function isShareExtensionUrl(path: string): boolean {
  try {
    return path.includes(`dataUrl=${getShareExtensionKey()}`);
  } catch {
    return path.includes("dataUrl=");
  }
}

export function redirectSystemPath({
  path,
  initial,
}: {
  path: string;
  initial: boolean;
}): string | null {
  if (typeof path === "string" && isShareExtensionUrl(path)) {
    // Returning null leaves the current screen in place (expo-router skips
    // falsy paths); on a cold start the app opens on its home route.
    return initial ? "/" : null;
  }
  return path;
}
