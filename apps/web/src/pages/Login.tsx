import { Alert, Anchor, Button, Center, Paper, PasswordInput, Stack, Text, TextInput, Title } from "@mantine/core";
import { useForm } from "@mantine/form";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { api, errorMessage, unwrap } from "../api/client";
import { auth } from "../auth/store";

export function LoginPage({ audience }: { audience: "tenant" | "platform" }) {
  const nav = useNavigate();
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const form = useForm({ initialValues: { org_slug: "", email: "", password: "" } });
  const platform = audience === "platform";

  const submit = form.onSubmit(async (v) => {
    setErr(null);
    setBusy(true);
    try {
      const res = platform
        ? await unwrap(api.POST("/api/platform/auth/login", { body: { email: v.email, password: v.password } }))
        : await unwrap(api.POST("/api/auth/login", { body: v }));
      auth.set({ token: res.access_token, aud: audience });
      nav(platform ? "/platform/tenants" : "/", { replace: true });
    } catch (e) {
      setErr(errorMessage(e));
    } finally {
      setBusy(false);
    }
  });

  return (
    <Center mih="100vh" bg="var(--bg-canvas)">
      <Paper p="xl" w={400} maw="calc(100vw - 32px)">
        <form onSubmit={submit}>
          <Stack>
            <div>
              <Title order={3}>{platform ? "Platform sign in" : "Sign in"}</Title>
              <Text size="sm" c="dimmed">{platform ? "Super admin console" : "ORQESTRA workflow automation"}</Text>
            </div>
            {err && <Alert color="red" variant="light">{err}</Alert>}
            {!platform && <TextInput label="Organisation" placeholder="acme" required {...form.getInputProps("org_slug")} />}
            <TextInput label="Email" type="email" required autoComplete="username" {...form.getInputProps("email")} />
            <PasswordInput label="Password" required autoComplete="current-password" {...form.getInputProps("password")} />
            <Button type="submit" loading={busy} fullWidth>Sign in</Button>
            <Text size="xs" ta="center">
              {platform ? <Anchor component={Link} to="/login">Organisation sign in</Anchor>
                : <Anchor component={Link} to="/platform/login">Super admin sign in</Anchor>}
            </Text>
          </Stack>
        </form>
      </Paper>
    </Center>
  );
}
