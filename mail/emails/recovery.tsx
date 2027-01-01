import React from "react";
import {
  Html,
  Head,
  Preview,
  Body,
  Container,
  Section,
  Text,
  Heading,
  Hr,
} from "react-email";

export default function Recovery({
  code = "minta1-0123456789abcdef0123456789abcdef",
  name = "Attila",
}: {
  code?: string;
  name?: string;
}) {
  return (
    <Html lang="hu">
      <Head />
      <Preview>
        Jelszócsere a Home Controlban. A kód 15 percig érvényes.
      </Preview>
      <Body
        style={{
          backgroundColor: "#09121e",
          fontFamily: "Segoe UI,Arial,sans-serif",
          margin: 0,
          padding: "32px 12px",
        }}
      >
        <Container
          style={{
            maxWidth: "520px",
            backgroundColor: "#152132",
            borderRadius: 22,
            border: "1px solid #29394c",
            overflow: "hidden",
          }}
        >
          <Section style={{ padding: "28px 30px 12px" }}>
            <Text
              style={{
                fontWeight: 700,
                fontSize: 18,
                color: "#5eead4",
                margin: "0 0 28px",
              }}
            >
              ⌂ &nbsp; Home Control
            </Text>
            <Heading
              style={{
                color: "#f8fafc",
                fontSize: 26,
                lineHeight: "32px",
                letterSpacing: "-0.6px",
                margin: "0 0 20px",
              }}
            >
              Jelszó helyreállítása
            </Heading>
            <Text
              style={{ color: "#e2e8f0", fontSize: 16, lineHeight: "25px" }}
            >
              Szia, {name}!
            </Text>
            <Text
              style={{ color: "#cbd5e1", fontSize: 16, lineHeight: "25px" }}
            >
              A Home Control belépési képernyőjén válaszd az „Elfelejtettem a
              jelszavam” lehetőséget, majd másold be az alábbi kódot.
            </Text>
            <Section
              style={{
                backgroundColor: "#0b1725",
                border: "1px solid #285453",
                borderRadius: 14,
                margin: "22px 0",
                padding: "18px",
              }}
            >
              <Text
                style={{
                  margin: 0,
                  color: "#5eead4",
                  fontSize: 12,
                  letterSpacing: "1.3px",
                  fontWeight: 700,
                }}
              >
                HELYREÁLLÍTÓ KÓD
              </Text>
              <Text
                style={{
                  fontFamily: "Consolas,monospace",
                  fontSize: 16,
                  lineHeight: "24px",
                  margin: "10px 0",
                  color: "#ffffff",
                  wordBreak: "break-all",
                  userSelect: "all",
                }}
              >
                {code}
              </Text>
              <Text style={{ margin: 0, fontSize: 13, color: "#a6b9cf" }}>
                Egyszer használható, 15 percig érvényes.
              </Text>
            </Section>
            <Text
              style={{ color: "#cbd5e1", fontSize: 14, lineHeight: "22px" }}
            >
              Ne oszd meg a kódot senkivel. Ha nem te kérted a jelszócserét,
              hagyd figyelmen kívül ezt a levelet. A jelszavad változatlan
              marad.
            </Text>
            <Hr style={{ borderColor: "#304056", margin: "22px 0 12px" }} />
            <Text style={{ fontSize: 12, color: "#99acc3" }}>
              Home Control · Fiókbiztonság
            </Text>
          </Section>
        </Container>
      </Body>
    </Html>
  );
}
