/**
 * urlNormalizer (mobile) — unit tests.
 * Mirrors web + backend test cases.
 */

import {
  extractSharedVideoUrl,
  normalizeUrl,
  normalizeVideoUrl,
} from "../urlNormalizer";

describe("normalizeUrl", () => {
  describe("YouTube native schemes", () => {
    it.each([
      [
        "vnd.youtube://watch?v=dQw4w9WgXcQ",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
      ],
      [
        "youtube://watch?v=dQw4w9WgXcQ",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
      ],
      [
        "vnd.youtube:dQw4w9WgXcQ",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
      ],
    ])("rewrites %s", (raw, expected) => {
      expect(normalizeUrl(raw)).toBe(expected);
    });
  });

  describe("Android intent links", () => {
    it.each([
      [
        "intent://www.youtube.com/watch?v=dQw4w9WgXcQ#Intent;package=com.google.android.youtube;end",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
      ],
      [
        "intent://m.youtube.com/watch?v=dQw4w9WgXcQ#Intent;scheme=https;package=com.google.android.youtube;end",
        "https://m.youtube.com/watch?v=dQw4w9WgXcQ",
      ],
      [
        "intent://www.tiktok.com/@user/video/7123456789012345678#Intent;package=com.zhiliaoapp.musically;end",
        "https://www.tiktok.com/@user/video/7123456789012345678",
      ],
      [
        "intent://vm.tiktok.com/ZMabc123/#Intent;package=com.zhiliaoapp.musically;end",
        "https://vm.tiktok.com/ZMabc123/",
      ],
    ])("rewrites %s", (raw, expected) => {
      expect(normalizeUrl(raw)).toBe(expected);
    });
  });

  describe("TikTok native schemes", () => {
    it.each([
      [
        "snssdk1233://aweme/detail/7123456789012345678",
        "https://www.tiktok.com/@_/video/7123456789012345678",
      ],
      [
        "tiktok://aweme/detail/7123456789012345678",
        "https://www.tiktok.com/@_/video/7123456789012345678",
      ],
      [
        "tiktok://www.tiktok.com/@user/video/7123456789012345678",
        "https://www.tiktok.com/@_/video/7123456789012345678",
      ],
    ])("rewrites %s", (raw, expected) => {
      expect(normalizeUrl(raw)).toBe(expected);
    });
  });

  it("passes through canonical https URLs", () => {
    expect(normalizeUrl("https://www.youtube.com/watch?v=abc12345678")).toBe(
      "https://www.youtube.com/watch?v=abc12345678",
    );
  });

  it("strips whitespace", () => {
    expect(normalizeUrl("  https://youtu.be/abc  ")).toBe(
      "https://youtu.be/abc",
    );
  });

  it("returns empty for empty input", () => {
    expect(normalizeUrl("")).toBe("");
  });
});

describe("normalizeVideoUrl", () => {
  describe("recognizes canonical https URLs", () => {
    it.each([
      ["https://www.youtube.com/watch?v=dQw4w9WgXcQ", "youtube", "dQw4w9WgXcQ"],
      ["https://youtu.be/dQw4w9WgXcQ", "youtube", "dQw4w9WgXcQ"],
      ["https://youtube.com/shorts/abc123XYZ_-", "youtube", "abc123XYZ_-"],
      ["https://www.youtube.com/embed/dQw4w9WgXcQ", "youtube", "dQw4w9WgXcQ"],
      [
        "https://www.tiktok.com/@user/video/7123456789012345678",
        "tiktok",
        "7123456789012345678",
      ],
      ["https://vm.tiktok.com/ZMabc123/", "tiktok", "ZMabc123"],
      [
        "https://m.tiktok.com/v/7123456789012345678",
        "tiktok",
        "7123456789012345678",
      ],
    ])("%s → %s/%s", (url, platform, videoId) => {
      const result = normalizeVideoUrl(url);
      expect(result).not.toBeNull();
      expect(result!.platform).toBe(platform);
      expect(result!.videoId).toBe(videoId);
    });
  });

  describe("recognizes mobile/intent inputs end-to-end", () => {
    it.each([
      ["vnd.youtube://watch?v=dQw4w9WgXcQ", "youtube", "dQw4w9WgXcQ"],
      ["youtube://watch?v=dQw4w9WgXcQ", "youtube", "dQw4w9WgXcQ"],
      [
        "intent://www.youtube.com/watch?v=dQw4w9WgXcQ#Intent;package=com.google.android.youtube;end",
        "youtube",
        "dQw4w9WgXcQ",
      ],
      [
        "snssdk1233://aweme/detail/7123456789012345678",
        "tiktok",
        "7123456789012345678",
      ],
      [
        "tiktok://aweme/detail/7123456789012345678",
        "tiktok",
        "7123456789012345678",
      ],
      [
        "intent://www.tiktok.com/@user/video/7123456789012345678#Intent;package=com.zhiliaoapp.musically;end",
        "tiktok",
        "7123456789012345678",
      ],
      [
        "intent://vm.tiktok.com/ZMabc123/#Intent;package=com.zhiliaoapp.musically;end",
        "tiktok",
        "ZMabc123",
      ],
    ])("%s → %s/%s", (raw, platform, videoId) => {
      const result = normalizeVideoUrl(raw);
      expect(result).not.toBeNull();
      expect(result!.platform).toBe(platform);
      expect(result!.videoId).toBe(videoId);
    });
  });

  describe("rejects non-video URLs", () => {
    it.each([
      "https://vimeo.com/123456",
      "https://www.facebook.com/LeMonde",
      "https://example.com",
      "not a url",
      "",
      "https://www.tiktok.com/discover",
      "https://www.tiktok.com/@user",
    ])("%s → null", (raw) => {
      expect(normalizeVideoUrl(raw)).toBeNull();
    });
  });
});

describe("share-sheet links (2026-11-30)", () => {
  it.each([
    [
      "https://vt.tiktok.com/ZSxyz9k/",
      "tiktok",
      "ZSxyz9k",
      "https://vt.tiktok.com/ZSxyz9k/",
    ],
    [
      "https://vm.tiktok.com/ZMabc123/?_t=8xYz&_r=1",
      "tiktok",
      "ZMabc123",
      "https://vm.tiktok.com/ZMabc123/",
    ],
    [
      "https://www.tiktok.com/t/ZT8abcd/",
      "tiktok",
      "ZT8abcd",
      "https://www.tiktok.com/t/ZT8abcd/",
    ],
    [
      "https://www.tiktok.com/@jean.dupont/video/7312345678901234567?is_from_webapp=1&sender_device=pc&u_code=abc",
      "tiktok",
      "7312345678901234567",
      "https://www.tiktok.com/@jean.dupont/video/7312345678901234567",
    ],
    [
      "https://www.tiktok.com/@a_b/photo/7312345678901234567?lang=fr",
      "tiktok",
      "7312345678901234567",
      "https://www.tiktok.com/@a_b/photo/7312345678901234567",
    ],
    [
      "https://m.tiktok.com/v/7312345678901234567.html?u_code=x",
      "tiktok",
      "7312345678901234567",
      "https://m.tiktok.com/v/7312345678901234567.html",
    ],
    [
      "https://youtu.be/dQw4w9WgXcQ?si=AbCdEf123",
      "youtube",
      "dQw4w9WgXcQ",
      "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    ],
    [
      "https://youtube.com/shorts/abc123XYZ_-?si=xyz",
      "youtube",
      "abc123XYZ_-",
      "https://www.youtube.com/shorts/abc123XYZ_-",
    ],
    [
      "https://www.youtube.com/live/dQw4w9WgXcQ?si=xyz",
      "youtube",
      "dQw4w9WgXcQ",
      "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    ],
    [
      "https://m.youtube.com/watch?feature=share&v=dQw4w9WgXcQ&pp=ygU",
      "youtube",
      "dQw4w9WgXcQ",
      "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    ],
    [
      "https://music.youtube.com/watch?v=dQw4w9WgXcQ&list=RD",
      "youtube",
      "dQw4w9WgXcQ",
      "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    ],
    [
      "youtu.be/dQw4w9WgXcQ",
      "youtube",
      "dQw4w9WgXcQ",
      "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    ],
  ])("%s → %s/%s without tracking", (raw, platform, videoId, canonical) => {
    const result = normalizeVideoUrl(raw);
    expect(result).not.toBeNull();
    expect(result!.platform).toBe(platform);
    expect(result!.videoId).toBe(videoId);
    expect(result!.canonicalUrl).toBe(canonical);
  });

  it.each([
    "https://evil.example/watch?v=dQw4w9WgXcQ&x=youtube.com",
    "https://www.youtube.com.evil.example/watch?v=dQw4w9WgXcQ",
    "https://user@www.tiktok.com/@u/video/7312345678901234567",
    "https://www.tiktok.com:8443/@u/video/7312345678901234567",
    "http://169.254.169.254/latest/?vm.tiktok.com/ZMabc123",
    "https://www.tiktok.com/tag/fyp",
    "https://www.youtube.com/@chaine",
  ])("rejects %s", (raw) => {
    expect(normalizeVideoUrl(raw)).toBeNull();
  });
});

describe("extractSharedVideoUrl", () => {
  it("finds the TikTok link inside the share text", () => {
    const found = extractSharedVideoUrl(
      "Regarde cette vidéo de @chef.lyon ! #recette https://vm.tiktok.com/ZMabc123/?_r=1 (via TikTok)",
    );
    expect(found?.canonicalUrl).toBe("https://vm.tiktok.com/ZMabc123/");
  });

  it("ignores trailing punctuation", () => {
    expect(
      extractSharedVideoUrl("Vu ici : https://youtu.be/dQw4w9WgXcQ.")?.videoId,
    ).toBe("dQw4w9WgXcQ");
  });

  it("skips non-video links before the video", () => {
    expect(
      extractSharedVideoUrl(
        "https://example.com/blog puis https://www.youtube.com/watch?v=dQw4w9WgXcQ",
      )?.videoId,
    ).toBe("dQw4w9WgXcQ");
  });

  it.each([null, undefined, "", "pas de lien", "https://vimeo.com/123"])(
    "returns null for %s",
    (text) => {
      expect(extractSharedVideoUrl(text)).toBeNull();
    },
  );
});

describe("Instagram & Facebook (2026-12-02)", () => {
  it.each([
    [
      "https://www.instagram.com/reel/C9xYz123AbC/?igsh=MWx0c2Zz",
      "instagram",
      "ig_C9xYz123AbC",
      "https://www.instagram.com/reel/C9xYz123AbC/",
    ],
    [
      "instagram.com/reels/C9xYz123AbC",
      "instagram",
      "ig_C9xYz123AbC",
      "https://www.instagram.com/reel/C9xYz123AbC/",
    ],
    [
      "https://www.instagram.com/jean.dupont/p/DAbc_d-12Xy/",
      "instagram",
      "ig_DAbc_d-12Xy",
      "https://www.instagram.com/p/DAbc_d-12Xy/",
    ],
    [
      "https://www.instagram.com/share/reel/BAxYz12/?igsh=abc",
      "instagram",
      "igs_BAxYz12",
      "https://www.instagram.com/share/reel/BAxYz12/",
    ],
    [
      "https://www.facebook.com/watch/?v=1234567890123&ref=sharing",
      "facebook",
      "fb_1234567890123",
      "https://www.facebook.com/watch/?v=1234567890123",
    ],
    [
      "https://m.facebook.com/reel/1122334455667788?mibextid=abc",
      "facebook",
      "fb_1122334455667788",
      "https://www.facebook.com/reel/1122334455667788",
    ],
    [
      "https://www.facebook.com/LeMonde/videos/un-titre/556677889900/",
      "facebook",
      "fb_556677889900",
      "https://www.facebook.com/LeMonde/videos/556677889900",
    ],
    [
      "https://www.facebook.com/share/r/1AbCdEfGh/?mibextid=wwXIfr",
      "facebook",
      "fbs_1AbCdEfGh",
      "https://www.facebook.com/share/r/1AbCdEfGh/",
    ],
    [
      "https://fb.watch/qWeRtY12/",
      "facebook",
      "fbs_qWeRtY12",
      "https://fb.watch/qWeRtY12/",
    ],
  ])("%s", (raw, platform, videoId, canonicalUrl) => {
    const result = normalizeVideoUrl(raw);
    expect(result).not.toBeNull();
    expect(result!.platform).toBe(platform);
    expect(result!.videoId).toBe(videoId);
    expect(result!.canonicalUrl).toBe(canonicalUrl);
  });

  it.each([
    "https://instagram.com.evil.io/reel/C9xYz123AbC/",
    "https://evil.example/?instagram.com/reel/C9xYz123AbC/",
    "https://user@www.instagram.com/reel/C9xYz123AbC/",
    "https://www.instagram.com/jean.dupont/",
    "https://www.instagram.com/explore/tags/cuisine/",
    "https://www.facebook.com/LeMonde/posts/123456789",
    "https://www.facebook.com/watch/?v=pasunid",
    "https://www.facebook.com:8443/reel/1122334455667788",
  ])("rejects %s", (raw) => {
    expect(normalizeVideoUrl(raw)).toBeNull();
  });

  it("finds the Instagram link inside the share text", () => {
    expect(
      extractSharedVideoUrl(
        "Regarde ce reel ! https://www.instagram.com/reel/C9xYz123AbC/?igsh=xyz",
      )?.canonicalUrl,
    ).toBe("https://www.instagram.com/reel/C9xYz123AbC/");
  });
});
