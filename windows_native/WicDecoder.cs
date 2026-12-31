using System;
using System.Drawing;
using System.Drawing.Imaging;
using System.Runtime.InteropServices;

namespace WindowsAIAssistant.Native
{
    // Windows Imaging Component scales decoded frames directly into a small native bitmap.
    // No full-size managed pixel array is retained by the chat feed.
    internal static class WicDecoder
    {
        [DllImport("ole32.dll")] private static extern int CoCreateInstance(ref Guid clsid,IntPtr outer,uint context,ref Guid iid,out IntPtr instance);
        [UnmanagedFunctionPointer(CallingConvention.StdCall,CharSet=CharSet.Unicode)] private delegate int OpenDecoder(IntPtr self,[MarshalAs(UnmanagedType.LPWStr)]string file,IntPtr vendor,uint access,uint options,out IntPtr decoder);
        [UnmanagedFunctionPointer(CallingConvention.StdCall)] private delegate int GetFrame(IntPtr self,uint frame,out IntPtr source);
        [UnmanagedFunctionPointer(CallingConvention.StdCall)] private delegate int GetSize(IntPtr self,out uint width,out uint height);
        [UnmanagedFunctionPointer(CallingConvention.StdCall)] private delegate int CreateObject(IntPtr self,out IntPtr value);
        [UnmanagedFunctionPointer(CallingConvention.StdCall)] private delegate int InitScaler(IntPtr self,IntPtr source,uint width,uint height,int interpolation);
        [UnmanagedFunctionPointer(CallingConvention.StdCall)] private delegate int InitConverter(IntPtr self,IntPtr source,ref Guid format,int dither,IntPtr palette,double alpha,int paletteType);
        [UnmanagedFunctionPointer(CallingConvention.StdCall)] private delegate int CopyPixels(IntPtr self,IntPtr rect,uint stride,uint bytes,IntPtr buffer);
        private static T Method<T>(IntPtr pointer,int index) where T:class{return Marshal.GetDelegateForFunctionPointer(Marshal.ReadIntPtr(Marshal.ReadIntPtr(pointer),index*IntPtr.Size),typeof(T)) as T;}
        private static void Check(int hresult){if(hresult<0)Marshal.ThrowExceptionForHR(hresult);}
        private static void Release(IntPtr pointer){if(pointer!=IntPtr.Zero)Marshal.Release(pointer);}
        internal static int SuccessfulImages {get;private set;}

        internal static Bitmap Fit(string path,int maxWidth,int maxHeight)
        {
            IntPtr factory=IntPtr.Zero,decoder=IntPtr.Zero,frame=IntPtr.Zero,scaler=IntPtr.Zero,converter=IntPtr.Zero;Bitmap bitmap=null;
            try
            {
                var clsid=new Guid("cacaf262-9370-4615-a13b-9f5539da4c0a");var iid=new Guid("ec5ec8a9-c395-4314-9c77-54d7a935ff70");Check(CoCreateInstance(ref clsid,IntPtr.Zero,1,ref iid,out factory));
                Check(Method<OpenDecoder>(factory,3)(factory,path,IntPtr.Zero,0x80000000u,0,out decoder));Check(Method<GetFrame>(decoder,13)(decoder,0,out frame));
                uint originalWidth,originalHeight;Check(Method<GetSize>(frame,3)(frame,out originalWidth,out originalHeight));if(originalWidth==0||originalHeight==0)return null;
                double scale=Math.Min(1,Math.Min((double)Math.Max(1,maxWidth)/originalWidth,(double)Math.Max(1,maxHeight)/originalHeight));int width=Math.Max(1,(int)Math.Round(originalWidth*scale)),height=Math.Max(1,(int)Math.Round(originalHeight*scale));IntPtr source=frame;
                if(width!=originalWidth||height!=originalHeight){Check(Method<CreateObject>(factory,11)(factory,out scaler));Check(Method<InitScaler>(scaler,8)(scaler,frame,(uint)width,(uint)height,3));source=scaler;}
                Check(Method<CreateObject>(factory,10)(factory,out converter));var pbgra=new Guid("6fddc324-4e03-4bfe-b185-3d77768dc910");Check(Method<InitConverter>(converter,8)(converter,source,ref pbgra,0,IntPtr.Zero,0,0));
                bitmap=new Bitmap(width,height,PixelFormat.Format32bppPArgb);BitmapData bits=bitmap.LockBits(new Rectangle(0,0,width,height),ImageLockMode.WriteOnly,PixelFormat.Format32bppPArgb);
                try{if(bits.Stride<0)throw new InvalidOperationException("非连续位图");Check(Method<CopyPixels>(converter,7)(converter,IntPtr.Zero,(uint)bits.Stride,checked((uint)(bits.Stride*height)),bits.Scan0));}
                finally{bitmap.UnlockBits(bits);}
                SuccessfulImages++;Bitmap result=bitmap;bitmap=null;return result;
            }
            catch{return null;}
            finally{if(bitmap!=null)bitmap.Dispose();Release(converter);Release(scaler);Release(frame);Release(decoder);Release(factory);}
        }
    }
}
