from fastapi import APIRouter,Request

router = APIRouter()

@router.get("/test")
async def test_hello(request:Request):
    user_id = request.app.state.user_id
    print(user_id)