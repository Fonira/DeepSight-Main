/**
 * appRoutes.test.ts — routes du chat (`/conversation`) et des révisions.
 */
import { conversationRoute, reviseRoute } from "../appRoutes";

describe("conversationRoute", () => {
  it("ouvre le chat d'une vidéo", () => {
    expect(conversationRoute(42)).toEqual({
      pathname: "/conversation",
      params: { summaryId: "42" },
    });
  });

  it("passe la dictée, le texte pré-rempli et le titre", () => {
    expect(
      conversationRoute("7", {
        dictate: true,
        prefill: "Explique-moi ce passage",
        title: "Ma vidéo",
      }).params,
    ).toEqual({
      summaryId: "7",
      dictate: "1",
      prefill: "Explique-moi ce passage",
      title: "Ma vidéo",
    });
  });

  it("n'ajoute pas la dictée quand elle n'est pas demandée", () => {
    expect(conversationRoute(12, { dictate: false }).params).toEqual({
      summaryId: "12",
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
