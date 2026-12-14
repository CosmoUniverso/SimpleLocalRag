"""Exact Windows x64 CPU server files from the official PrismML release."""

TAG = 'prism-b12335-2a9effa'
ARCHIVE_NAME = 'llama-prism-b12335-2a9effa-bin-win-cpu-x64.zip'
ARCHIVE_SHA256 = '8898044e71548bb74e2168351461e55335127dcba45b92f235a403eefb18b3c1'

# filename: (size, SHA-256)
CPU_FILES = {
    'ggml-base.dll': (868352, '5b00e72be7fb43b03aca305c1323eb14c20952b2ec7db5dc273bf142d9eedd6b'),
    'ggml-cpu-alderlake.dll': (1551360, '73a099c99173b7cd1e5c8e315a0a9827cb919993ec364063e801a1a4079b7f1f'),
    'ggml-cpu-cannonlake.dll': (1902592, '1128ba4b2e32d46e3a7444aa1ae44c9f3a84fe2e2c9653a8faf37ff4d35b115d'),
    'ggml-cpu-cascadelake.dll': (1870848, '0db7e62d064c1e71556966c0e60b713d6fdec9a4c392cc720866865c2f2c8d0c'),
    'ggml-cpu-cooperlake.dll': (1880576, '480572f8e1f0c7ebd8f6ed832c6bfa4ede14894cec19d7a9d30bf8279f52436c'),
    'ggml-cpu-haswell.dll': (1562112, 'cb3cbeb497da959a32fddd01d717094871d59e29f5799b384a73e2e8ca921833'),
    'ggml-cpu-icelake.dll': (1878528, 'd650e65027f51ad5ffaba28b0b3b04c56790d6a3f00caba4bf659e191e784500'),
    'ggml-cpu-ivybridge.dll': (1360896, 'e5fa318cc06e7b93b6637640a6e26294358f63ab3e1d436ebfa74acf1a92e179'),
    'ggml-cpu-piledriver.dll': (1355776, '9b67e12f390f26675ddb915c046d5b40b9be019a57b76da2374663da38729250'),
    'ggml-cpu-sandybridge.dll': (1351680, '67b801233f34c9d9fecd1c24e43da63a6a6adcbfc7fe6f28c2e8cfce39924083'),
    'ggml-cpu-sapphirerapids.dll': (2157568, 'ef32d35feb4d543efe634ca4efe8eced2d91877efec9830424afe5b55b36e2b9'),
    'ggml-cpu-skylakex.dll': (1894400, 'c6fa45683ff93b3887726021b5d0bf91a717326f5c34508afaa354c5e3234985'),
    'ggml-cpu-sse42.dll': (980992, 'bd882a153e8f5632080b76de3b3b7ae165c78f00bb566e223e90210c62d87954'),
    'ggml-cpu-ssse3.dll': (996864, '7479221fa4c83e9646e7381f8882e5780553e2254572100ca6f1d709776133ff'),
    'ggml-cpu-x64.dll': (968192, '6d5a7c237e26e2202d8cb86977ec2f19e3f6617f8935a7c681b16360d219a754'),
    'ggml-cpu-zen4.dll': (1887744, 'f17e420f5917137559316a31bca288c0e5e59d184b83330053dd6f7f0e6cab95'),
    'ggml.dll': (78336, '91643aec420be8ee30869f4a569e35c2e530b1b5ee65bddaba851d9dd15929ca'),
    'libomp.dll': (856064, '1e4222f195d84e7355109d778e751dfe3c085e42c947f7fe3d7853181329dd40'),
    'llama-common.dll': (8382976, '1273115ba803f77e55460ac8a35ce9e7692886902eebac978aeab48e5b0b31b4'),
    'llama-server-impl.dll': (9681408, '6b7572c21315cc44255116dfefb9d2058cdd9ab739c45ed59de210210a1a027e'),
    'llama-server.exe': (9728, '75e3c93bbbfc0861239c35c1258f7d7e1a1d48811858fa1cfe08888f7311347f'),
    'llama.dll': (3814912, '2a1260f219fa92b4a53c434b73be5ec8e21d303c966b1be80be8e66f54079074'),
    'mtmd.dll': (1983488, '4d80a9ab7e4e7ba8e92c297d739b1e3f7223988a3a3d657e23af47455220d179'),
}
