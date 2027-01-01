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
  Button,
  Hr,
} from "react-email";

export default function Recovery({
  url = "https://example.invalid/reset",
  name = "Attila",
}: {
  url?: string;
  name?: string;
}) {
  return (
    <Html lang="hu">
      <Head />
      <Preview>
        Jelszócsere a Home Controlban. A hivatkozás 15 percig érvényes.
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
              Új jelszót kértél a Home Control-fiókodhoz. A párosított laptopon
              hagyd futni a Home Controlt, majd kattints az alábbi gombra. A
              böngészőben rögtön megadhatod az új jelszavadat.
            </Text>
            <Section style={{ textAlign: "center", margin: "24px 0" }}>
              <Button
                href={url}
                style={{
                  backgroundColor: "#5eead4",
                  color: "#071a20",
                  fontWeight: 700,
                  fontSize: 16,
                  borderRadius: 12,
                  padding: "15px 26px",
                }}
              >
                Új jelszó megadása
              </Button>
              <Text
                style={{ fontSize: 14, color: "#a6b9cf", margin: "14px 0 0" }}
              >
                A hivatkozás egyszer használható, 15 percig érvényes.
              </Text>
            </Section>
            <Text
              style={{ color: "#cbd5e1", fontSize: 14, lineHeight: "22px" }}
            >
              Ne oszd meg a hivatkozást senkivel. Ha nem te kérted a
              jelszócserét, hagyd figyelmen kívül ezt a levelet. A jelszavad
              változatlan marad.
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
