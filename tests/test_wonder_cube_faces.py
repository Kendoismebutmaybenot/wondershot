"""Run the real issue #87 attachment-selection and copy code with a recording Vulkan sink."""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from srccut import block

RUN_ALL_ARGS = ["--cxx", "{cxx}", "--headers", "{vulkan_headers}"]
ROOT = Path(__file__).resolve().parents[1]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cxx", default="clang++")
    ap.add_argument("--headers", type=Path, required=True)
    args = ap.parse_args()
    draw = (ROOT / "gpu/vk/vk_draw.cpp").read_text(encoding="utf-8")
    cpp = r'''
#define VK_NO_PROTOTYPES
#include <vulkan/vulkan_core.h>
#include <algorithm>
#include <atomic>
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <cstring>
struct {VkDriverId driver_id = VK_DRIVER_ID_INTEL_PROPRIETARY_WINDOWS;} dev;
bool env_on(const char* k) { return std::atoi(std::getenv(k)) != 0; }
void logf(const char*) {}
template<class T> T h(uintptr_t n) { return (T)n; }
constexpr auto fmt = VK_FORMAT_B10G11R11_UFLOAT_PACK32;
struct Texture {
    VkImageType type = VK_IMAGE_TYPE_2D; bool cube = true;
    uint32_t width = 128, height = 128, levels = 8, layers = 12;
    VkSampleCountFlagBits samples = VK_SAMPLE_COUNT_1_BIT;
    VkFormat format = fmt; VkImageUsageFlags usage = VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_TRANSFER_DST_BIT;
    VkImage image = h<VkImage>(1);
    struct FaceTarget {VkImageView view; VkImage image;};
} cube, other;
struct Targets {
    int n = 6; Texture* depth = nullptr; bool has_proxy_images = false;
    uint32_t width=64, height=64;
    VkFormat color_format[8]{};
    Texture *color[8]{};
    uint32_t color_layer[8]{}, color_level[8]{};
    VkImageView color_view[8]{}; VkImage proxy_image[8]{};
};
constexpr uint64_t shader = 0x3255c58aaf968eabULL;
unsigned fail=12, acquisitions=0;
Texture::FaceTarget* face_target(Texture& t,uint32_t mip,uint32_t layer) {
    assert(&t==&cube); assert(mip>0 && mip<8); assert(layer<12);
    static Texture::FaceTarget f;
    ++acquisitions;
    if (layer==fail) return nullptr;
    f={h<VkImageView>(200+10*mip+layer),h<VkImage>(900+10*mip+layer)};
    return &f;
}
Targets target(unsigned mip=1) {
    Targets a; a.width=a.height=128>>mip;
    for(int i=0;i<6;++i){
        a.color[i]=&cube; a.color_format[i]=fmt; a.color_level[i]=mip;
        a.color_layer[i]=(mip % 2 ? 6 : 0)+5-i; a.color_view[i]=h<VkImageView>(10+i);
    }
    return a;
}
unsigned copies=0, bc=0; VkImage src,dst; VkImageCopy region{};
void vkCmdCopyImage(VkCommandBuffer,VkImage a,VkImageLayout al,VkImage b,VkImageLayout bl,uint32_t n,const VkImageCopy* r){
    assert(n==1 && al==VK_IMAGE_LAYOUT_GENERAL && bl==VK_IMAGE_LAYOUT_GENERAL);
    ++copies;src=a;dst=b;region=*r;
}
void copy_block_attachment(VkCommandBuffer,const Texture&,VkImage,uint32_t,uint32_t,bool){++bc;}
''' + block(draw, "void separate_wonder_cube_faces(") + "\n" + block(draw, "void copy_pass_attachment(") + r'''
int main(int argc,char** argv){
    assert(argc==2);
    if(!strcmp(argv[1],"other")) dev.driver_id=VK_DRIVER_ID_MESA_LLVMPIPE;
    bool should=!strcmp(argv[1],"on");
    for(uint32_t m=1;m<=7;m++){
        Targets a=target(m);
        separate_wonder_cube_faces(a,shader);
        assert(a.has_proxy_images==should);
        for(int i=0;i<6;i++) {
            unsigned layer=a.color_layer[i];
            assert(a.color[i]==&cube && a.color_format[i]==fmt && a.color_level[i]==m);
            if (!should){assert(a.color_view[i]==h<VkImageView>(10+i) && !a.proxy_image[i]); continue;}
            assert(a.color_view[i]==h<VkImageView>(200+10*m+layer));
            assert(a.proxy_image[i]==h<VkImage>(900+10*m+layer));
            for(bool load: {true,false}){
                copy_pass_attachment({},cube,a.proxy_image[i],m,layer,load);
                assert(src==(load?cube.image:a.proxy_image[i]) && dst==(load?a.proxy_image[i]:cube.image));
                auto c=load?region.srcSubresource:region.dstSubresource,f=load?region.dstSubresource:region.srcSubresource;
                assert(c.aspectMask==VK_IMAGE_ASPECT_COLOR_BIT && f.aspectMask==VK_IMAGE_ASPECT_COLOR_BIT);
                assert(c.mipLevel==m && c.baseArrayLayer==layer && c.layerCount==1);
                assert(!f.mipLevel && !f.baseArrayLayer && f.layerCount==1);
                assert(region.extent.width==a.width && region.extent.height==a.height && region.extent.depth==1);
                assert(!region.srcOffset.x && !region.srcOffset.y && !region.srcOffset.z);
                assert(!region.dstOffset.x && !region.dstOffset.y && !region.dstOffset.z);
            }
        }
    }
    if(!should){assert(!acquisitions && !copies);return 0;}
    assert(acquisitions==42 && copies==84 && !bc);
    for(int k=0;k<13;k++) {
        Targets a=target(); uint64_t key=shader; auto saved=cube;
        switch(k){
        case 0:key++;break; case 1:a.n--;break; case 2:a.depth=&cube;break;
        case 3:a.color_layer[4]=a.color_layer[5];break; case 4:a.color[5]=&other;break;
        case 5:a.color_format[3]=VK_FORMAT_R32_UINT;break; case 6:a.color_level[4]++;break;
        case 7:cube.usage=VK_IMAGE_USAGE_TRANSFER_DST_BIT;break; case 8:cube.cube=false;break;
        case 9:a.width--;break; case 10:cube.samples=VK_SAMPLE_COUNT_2_BIT;break;
        case 11:a.color_layer[2]=12;break; case 12:a.color[0]=nullptr;break;
        }
        separate_wonder_cube_faces(a,key);
        assert(!a.has_proxy_images && acquisitions==42);
        cube=saved;
    }
    for(fail=6;fail<12;fail++){
        auto a=target();separate_wonder_cube_faces(a,shader);assert(!a.has_proxy_images);
        for(int i=0;i<6;i++)assert(a.color_view[i]==h<VkImageView>(10+i) && !a.proxy_image[i]);
    }
    cube.type=VK_IMAGE_TYPE_3D;copy_pass_attachment({},cube,{},3,2,true);assert(bc==1 && copies==84);
}
'''
    import os
    with tempfile.TemporaryDirectory(prefix="wonder-cube-mips-") as tmp:
        src, exe = Path(tmp) / "cube.cpp", Path(tmp) / "cube.exe"
        src.write_text(cpp, encoding="utf-8")
        subprocess.run([args.cxx, "-std=c++20", "-O2", "-Wall", "-Werror", "-I"+str(args.headers), str(src), "-o", str(exe)], check=True)
        for switch, case in [(None, "on"), (None, "other"), ("0", "off"), ("1", "on")]:
            env = os.environ.copy()
            env.pop("RX_VK_SEPARATE_CUBE_FACES", None)
            if switch is not None:
                env["RX_VK_SEPARATE_CUBE_FACES"] = switch
            subprocess.run([str(exe), case], env=env, check=True)
    print("cube-mip selection/copy tests passed")


if __name__ == "__main__":
    main()
