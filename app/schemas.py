from pydantic import BaseModel, Field

class GenerateRequest(BaseModel):
    idea: str = Field(min_length=10, max_length=2000)
    style: str = Field(default="cinematic 3D animation", max_length=100)
    aspect_ratio: str = Field(default="9:16", pattern=r"^(9:16|16:9|1:1)$")
    scene_count: int = Field(default=10, ge=5, le=15, multiple_of=5)
    language: str = Field(default="Russian", max_length=30)

class Scene(BaseModel):
    number: int
    title: str
    story: str
    visual_prompt: str
    animation_prompt: str
    camera: str
    sound: str
    duration_seconds: int = Field(default=5, ge=1, le=30)

class Character(BaseModel):
    name: str
    fixed_appearance: str
    wardrobe: str = ""

class ProductionPackage(BaseModel):
    title: str
    logline: str
    style_guide: str
    aspect_ratio: str
    characters: list[Character]
    scenes: list[Scene]
