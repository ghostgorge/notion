import httpx


async def user_id(client: httpx.AsyncClient) -> str:
    return (await client.get("/api/auth/me")).json()["id"]
