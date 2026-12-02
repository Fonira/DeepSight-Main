/**
 * appRoutes.test.ts — routes du chat/appel (`/conversation`) et des révisions.
 */
import { conversationRoute, reviseRoute } from "../appRoutes";

describe("conversationRoute", () => {
  it("ouvre le chat d'une vidéo par défaut", () => {
    expect(conversationRoute(42)).toEqual({
      pathname: "/conversation",
      params: { mode: "chat", summaryId: "42" },
    });
  });

  it("passe le mode appel, le texte pré-rempli et le titre", () => {
    expect(
      conversationRoute("7", {
        mode: "call",
        prefill: "Explique-moi ce passage",
        title: "Ma vidéo",
      }).params,
    ).toEqual({
      mode: "call",
      summaryId: "7",
      prefill: "Explique-moi ce passage",
      title: "Ma vidéo",
    });
  });

  it("ouvre le Tuteur vocal sans vidéo", () => {
    expect(
      conversationRoute(null, { agent: "knowledge_tutor", mode: "call" }),
    ).toEqual({
      pathname: "/conversation",
      params: { mode: "call", agent: "knowledge_tutor" },
    });
  });
});

describe("reviseRoute", () => {
  it("ouvre la révision d'une vidéo", () => {
    expect(reviseRoute(12)).toEqual({
      pathname: "/(tabs)/revise/[id]",
      params: { id: "12" },
    });
  });

  it("peut ouvrir directement un mode", () => {
    expect(reviseRoute("3", "quiz").params).toEqual({ id: "3", mode: "quiz" });
  });
});
