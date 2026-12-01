/**
 * conversationFeed — fil unifié chat texte + appel vocal.
 *
 * Ce que l'agent ElevenLabs dit pendant l'appel doit apparaître dans le chat
 * tout de suite (réplique « live » du SDK), sans doublon quand sa version
 * persistée revient dans l'historique, et la voix de l'utilisateur reste
 * masquée (règle UX DeepSight).
 */

import {
  buildConversationFeed,
  parseServerTimestamp,
  type LiveVoiceTurn,
} from "../conversationFeed";
import type { ChatMessage } from "../../types";

const history = (overrides: Partial<ChatMessage>): ChatMessage => ({
  id: "1",
  role: "assistant",
  content: "",
  timestamp: "2026-12-01T09:00:00",
  ...overrides,
});

const live = (overrides: Partial<LiveVoiceTurn>): LiveVoiceTurn => ({
  text: "",
  source: "ai",
  timestamp: Date.UTC(2026, 11, 1, 9, 5, 0),
  voiceSessionId: "vs-1",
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
  it("affiche en direct ce que dit l'agent, après l'historique", () => {
    const feed = buildConversationFeed(
      [history({ id: "1", role: "user", content: "Résume la vidéo", source: "text" })],
      [live({ text: "La vidéo parle des trous noirs." })],
    );

    expect(feed.map((m) => m.content)).toEqual([
      "Résume la vidéo",
      "La vidéo parle des trous noirs.",
    ]);
    expect(feed[1]).toMatchObject({
      role: "assistant",
      source: "voice",
      voiceSpeaker: "agent",
      voiceSessionId: "vs-1",
    });
  });

  it("masque la voix de l'utilisateur, en direct comme persistée", () => {
    const feed = buildConversationFeed(
      [
        history({
          id: "2",
          role: "user",
          content: "parlé",
          source: "voice",
          voice_speaker: "user",
          voice_session_id: "vs-1",
        }),
      ],
      [live({ text: "dit au micro", source: "user" })],
    );

    expect(feed).toEqual([]);
  });

  it("remplace la bulle live par sa version persistée (même session, même texte)", () => {
    const feed = buildConversationFeed(
      [
        history({
          id: "3",
          content: "La vidéo parle  des trous noirs. ",
          source: "voice",
          voice_speaker: "agent",
          voice_session_id: "vs-1",
          timestamp: "2026-12-01T09:05:00",
        }),
      ],
      [live({ text: "La vidéo parle des trous noirs." })],
    );

    expect(feed).toHaveLength(1);
    expect(feed[0].id).toBe("3");
  });

  it("garde la bulle live si le même texte vient d'un autre appel", () => {
    const feed = buildConversationFeed(
      [
        history({
          id: "4",
          content: "D'accord.",
          source: "voice",
          voice_speaker: "agent",
          voice_session_id: "vs-old",
        }),
      ],
      [live({ text: "D'accord.", voiceSessionId: "vs-1" })],
    );

    expect(feed).toHaveLength(2);
  });

  it("ignore les répliques vides", () => {
    expect(buildConversationFeed([], [live({ text: "   " })])).toEqual([]);
  });

  it("trie texte et voix dans l'ordre chronologique", () => {
    const feed = buildConversationFeed(
      [
        history({ id: "a", role: "user", content: "question", source: "text", timestamp: "2026-12-01T09:00:00" }),
        history({ id: "b", content: "réponse écrite", source: "text", timestamp: "2026-12-01T09:10:00" }),
      ],
      [live({ text: "réponse orale", timestamp: Date.UTC(2026, 11, 1, 9, 5, 0) })],
    );

    expect(feed.map((m) => m.content)).toEqual([
      "question",
      "réponse orale",
      "réponse écrite",
    ]);
  });
});
