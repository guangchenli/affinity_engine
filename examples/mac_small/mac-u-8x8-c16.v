module mac(input [7:0] A, input [7:0] B, input [15:0] C, output [16:0] R);
  assign R = A*B + C;
endmodule
