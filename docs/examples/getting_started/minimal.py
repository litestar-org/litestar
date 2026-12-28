from litestar import Litestar, get
from litestar.params import FromPath


@get("/")
async def index() -> str:
    return "Hello, world!"


@get("/books/{book_id:int}")
async def get_book(book_id: FromPath[int]) -> dict[str, int]:
    return {"book_id": book_id}


app = Litestar([index, get_book])
