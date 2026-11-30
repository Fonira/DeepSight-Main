/**
 * Partage YouTube/TikTok → DeepSight : réception du contenu partagé.
 */
import { renderHook } from "@testing-library/react-native";
import AsyncStorage from "@react-native-async-storage/async-storage";
import { Alert } from "react-native";
import { useShareIntentContext } from "expo-share-intent";
import { useAuth } from "../../src/contexts/AuthContext";
import {
  PENDING_SHARE_URL_KEY,
  extractUrlFromText,
  savePendingShareUrl,
  takePendingShareUrl,
  useDeepSightShareIntent,
} from "../../src/hooks/useShareIntent";
import { redirectSystemPath } from "../../app/+native-intent";

const mockPush = jest.fn();
const mockReplace = jest.fn();

jest.mock("expo-share-intent", () => ({
  useShareIntentContext: jest.fn(),
  getShareExtensionKey: () => "deepsightShareKey",
}));
jest.mock("expo-router", () => ({
  useRouter: () => ({ push: mockPush, replace: mockReplace }),
}));
jest.mock("../../src/contexts/AuthContext", () => ({
  useAuth: jest.fn(),
}));

const mockedShareContext = useShareIntentContext as jest.Mock;
const mockedAuth = useAuth as jest.Mock;

function shareOf(text: string | null, webUrl: string | null = null) {
  const resetShareIntent = jest.fn();
  mockedShareContext.mockReturnValue({
    hasShareIntent: true,
    shareIntent: { text, webUrl, type: webUrl ? "weburl" : "text" },
    resetShareIntent,
    error: null,
  });
  return resetShareIntent;
}

beforeEach(async () => {
  jest.clearAllMocks();
  await AsyncStorage.clear();
  jest.spyOn(Alert, "alert").mockImplementation(() => {});
  mockedAuth.mockReturnValue({ isAuthenticated: true, isLoading: false });
});

describe("extractUrlFromText", () => {
  it("returns the canonical video URL without tracking parameters", () => {
    expect(
      extractUrlFromText(
        "Regarde ! https://www.tiktok.com/@chef/video/7312345678901234567?_t=8&_r=1 #fyp",
      ),
    ).toBe("https://www.tiktok.com/@chef/video/7312345678901234567");
    expect(extractUrlFromText("https://youtu.be/dQw4w9WgXcQ?si=abc")).toBe(
      "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    );
    expect(extractUrlFromText("https://example.com")).toBeNull();
  });
});

describe("pending share (signed-out user)", () => {
  it("round-trips once, then is gone", async () => {
    await savePendingShareUrl("https://vt.tiktok.com/ZSxyz9k/");
    expect(await takePendingShareUrl()).toBe("https://vt.tiktok.com/ZSxyz9k/");
    expect(await takePendingShareUrl()).toBeNull();
  });

  it("expires after 30 minutes", async () => {
    const now = Date.now();
    await AsyncStorage.setItem(
      PENDING_SHARE_URL_KEY,
      JSON.stringify({
        url: "https://youtu.be/dQw4w9WgXcQ",
        savedAt: now - 31 * 60 * 1000,
      }),
    );
    expect(await takePendingShareUrl()).toBeNull();
    expect(await AsyncStorage.getItem(PENDING_SHARE_URL_KEY)).toBeNull();
  });

  it("drops the undated value written by older versions", async () => {
    await AsyncStorage.setItem(PENDING_SHARE_URL_KEY, "https://youtu.be/dQw4w9WgXcQ");
    expect(await takePendingShareUrl()).toBeNull();
  });

  it("refuses a stored value that is not a video URL", async () => {
    await AsyncStorage.setItem(
      PENDING_SHARE_URL_KEY,
      JSON.stringify({ url: "https://evil.example/", savedAt: Date.now() }),
    );
    expect(await takePendingShareUrl()).toBeNull();
  });
});

describe("useDeepSightShareIntent", () => {
  it("opens the share screen with the cleaned URL when signed in", () => {
    const reset = shareOf(
      "Regarde https://vm.tiktok.com/ZMabc123/?_r=1",
      null,
    );
    renderHook(() => useDeepSightShareIntent());
    expect(reset).toHaveBeenCalled();
    expect(mockPush).toHaveBeenCalledWith({
      pathname: "/share-target",
      params: { url: "https://vm.tiktok.com/ZMabc123/" },
    });
  });

  it("prefers the shared web URL over the text", () => {
    shareOf("texte sans lien", "https://youtu.be/dQw4w9WgXcQ?si=x");
    renderHook(() => useDeepSightShareIntent());
    expect(mockPush).toHaveBeenCalledWith({
      pathname: "/share-target",
      params: { url: "https://www.youtube.com/watch?v=dQw4w9WgXcQ" },
    });
  });

  it("waits for the auth state on a cold start", () => {
    mockedAuth.mockReturnValue({ isAuthenticated: false, isLoading: true });
    const reset = shareOf("https://youtu.be/dQw4w9WgXcQ");
    renderHook(() => useDeepSightShareIntent());
    expect(reset).not.toHaveBeenCalled();
    expect(mockPush).not.toHaveBeenCalled();
    expect(mockReplace).not.toHaveBeenCalled();
  });

  it("keeps the video and sends a signed-out user to login", async () => {
    mockedAuth.mockReturnValue({ isAuthenticated: false, isLoading: false });
    shareOf("https://youtu.be/dQw4w9WgXcQ");
    renderHook(() => useDeepSightShareIntent());
    expect(mockReplace).toHaveBeenCalledWith("/(auth)");
    await new Promise((resolve) => setImmediate(resolve));
    expect(await takePendingShareUrl()).toBe(
      "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    );
  });

  it("explains when the shared content has no supported video", () => {
    const reset = shareOf("https://www.instagram.com/reel/abc/");
    renderHook(() => useDeepSightShareIntent());
    expect(reset).toHaveBeenCalled();
    expect(mockPush).not.toHaveBeenCalled();
    expect(Alert.alert).toHaveBeenCalledWith(
      "Lien non pris en charge",
      expect.any(String),
    );
  });

  it("ignores the same share delivered twice in a row", () => {
    shareOf("https://youtu.be/dQw4w9WgXcQ");
    const { rerender } = renderHook(() => useDeepSightShareIntent());
    shareOf("https://youtu.be/dQw4w9WgXcQ");
    rerender({});
    expect(mockPush).toHaveBeenCalledTimes(1);
  });
});

describe("+native-intent redirectSystemPath", () => {
  it("keeps expo-router off the share extension wake-up URL", () => {
    expect(
      redirectSystemPath({
        path: "deepsight://dataUrl=deepsightShareKey#weburl",
        initial: false,
      }),
    ).toBeNull();
    expect(
      redirectSystemPath({
        path: "deepsight://dataUrl=deepsightShareKey#text",
        initial: true,
      }),
    ).toBe("/");
  });

  it("leaves other deep links untouched", () => {
    expect(
      redirectSystemPath({ path: "deepsight://analysis/42", initial: false }),
    ).toBe("deepsight://analysis/42");
  });
});
