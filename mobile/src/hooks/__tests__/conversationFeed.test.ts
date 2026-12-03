/**
 * conversationFeed — fil du chat d'une vidéo.
 *
 * L'historique peut contenir les tours d'anciens appels vocaux : les répliques
 * de l'agent restent affichées, la voix transcrite de l'utilisateur reste
 * masquée (règle UX DeepSight), et le fil est trié par date.
 */

import {
  buildConversationFeed,
  parseServerTimestamp,
} from "../conversationFeed";
import type { ChatMessage } from "../../types";

const history = (overrides: Partial<ChatMessage>): ChatMessage => ({
  id: "1",
  role: "assistant",
  content: "",
  timestamp: "2026-12-01T09:00:00",
  ...overrides,
});

describe("parseServerTimestamp", () => {
  it("lit une date serveur sans fuseau comme de l'UTC", () => {
    expect(parseServerTimestamp("2026-12-01T09:00:00")).toBe(
      Date.UTC(2026, 11, 1, 9, 0, 0),
    );
    expect(parseServerTimestamp("2026-12-01T09:00:00.250000")).toBe(
      Date.UTC(2026, 11, 1, 9, 0, 0, 250),
    );
  });

  it("respecte un fuseau explicite", () => {
    expect(parseServerTimestamp("2026-12-01T09:00:00Z")).toBe(
      Date.UTC(2026, 11, 1, 9, 0, 0),
    );
    expect(parseServerTimestamp("2026-12-01T10:00:00+01:00")).toBe(
      Date.UTC(2026, 11, 1, 9, 0, 0),
    );
  });

  it("renvoie 0 pour une valeur absente ou illisible", () => {
    expect(parseServerTimestamp(undefined)).toBe(0);
    expect(parseServerTimestamp("")).toBe(0);
    expect(parseServerTimestamp("pas une date")).toBe(0);
  });
});

describe("buildConversationFeed", () => {
  it("garde les messages écrits et les répliques des anciens appels, triés par date", () => {
    const feed = buildConversationFeed([
      history({
        id: "b",
        role: "assistant",
        content: "Réplique vocale",
        source: "voice",
        voice_speaker: "agent",
        timestamp: "2026-12-01T09:05:00",
      }),
      history({
        id: "a",
        role: "user",
        content: "Question écrite",
        timestamp: "2026-12-01T09:00:00",
      }),
    ]);

    expect(feed.map((m) => m.id)).toEqual(["a", "b"]);
    expect(feed[0].source).toBe("text");
    expect(feed[1].source).toBe("voice");
  });

  it("masque la voix transcrite de l'utilisateur", () => {
    const feed = buildConversationFeed([
      history({
        id: "u",
        role: "user",
        content: "Ce que j'ai dit à voix haute",
        source: "voice",
        voice_speaker: "user",
      }),
      history({ id: "t", role: "assistant", content: "Réponse" }),
    ]);

    expect(feed.map((m) => m.id)).toEqual(["t"]);
  });

  it("renvoie un fil vide sans historique", () => {
    expect(buildConversationFeed([])).toEqual([]);
  });
});
